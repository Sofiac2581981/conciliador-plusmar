"""Funciones nuevas: calendario de cobros, auditoría de aranceles, costos por medio de pago, casos,
reclamos a Payway, conciliación bancaria y alertas. Todo lee la base propia (SQLite)."""
import csv
import io
import json
import re
import smtplib
import ssl
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from statistics import median
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from . import config, db, security
from .main_deps import auditar, ip_de, requiere, usuario_actual

router = APIRouter()
SIN_PRES = "Sin presentación"


def _ahora():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _rows(con, sql, p=()):
    return [dict(r) for r in con.execute(sql, p).fetchall()]


def _rango(desde, hasta, dias=29):
    h = date.fromisoformat(hasta) if hasta else date.today()
    d = date.fromisoformat(desde) if desde else h - timedelta(days=dias)
    if d > h:
        raise HTTPException(400, "Rango de fechas inválido")
    return d.isoformat(), h.isoformat()


def _p(v):
    return "$ " + f"{v or 0:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def familia(detalle: Optional[str]) -> str:
    """Agrupa el detalle de pago en familias: Visa crédito, Visa débito, Mastercard crédito, Mastercard débito."""
    t = (detalle or "").upper().replace("É", "E")
    marca = "Visa" if "VISA" in t else "Mastercard" if "MASTER" in t else "Otra"
    deb = any(x in t for x in ("DEBIT", "DEBITO", "DEDITO"))
    if marca == "Otra":
        return "Otra / sin dato"
    return f"{marca} {'débito' if deb else 'crédito'}"


# ------------------------------------------------------------------ calendario de cobros
@router.get("/api/calendario")
def calendario(mes: Optional[str] = None, u: dict = Depends(usuario_actual)):
    base = date.fromisoformat((mes or date.today().strftime("%Y-%m")) + "-01")
    fin = (base.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    d, h = base.isoformat(), fin.isoformat()
    with db.conexion() as con:
        r = con.execute("""SELECT SUM(neto) n, SUM(pagado) p FROM liquidaciones
                           WHERE fecha_de_pago >= ? AND pagado > 0""", ((date.today() - timedelta(days=60)).isoformat(),)).fetchone()
        ratio = (r["n"] / r["p"]) if r["p"] else 0.97
        estimado = _rows(con, """SELECT fecha_estimada_pago fecha, ROUND(SUM(IFNULL(importe_payway,0)),2) bruto,
                COUNT(DISTINCT op_key) operaciones FROM conciliacion
                WHERE estado_pago='Pendiente de pago' AND fecha_estimada_pago BETWEEN ? AND ? GROUP BY 1""", (d, h))
        cobrado = _rows(con, """SELECT fecha_de_pago fecha, ROUND(SUM(pagado),2) bruto, ROUND(SUM(neto),2) neto,
                COUNT(*) liquidaciones FROM liquidaciones WHERE fecha_de_pago BETWEEN ? AND ? GROUP BY 1""", (d, h))
    dias = {}
    for x in estimado:
        dias.setdefault(x["fecha"], {})["estimado_bruto"] = x["bruto"]
        dias[x["fecha"]]["estimado_neto"] = round(x["bruto"] * ratio, 2)
        dias[x["fecha"]]["estimado_operaciones"] = x["operaciones"]
    for x in cobrado:
        dias.setdefault(x["fecha"], {}).update({"cobrado_bruto": x["bruto"], "cobrado_neto": x["neto"], "liquidaciones": x["liquidaciones"]})
    lista = [{"fecha": k, **v} for k, v in sorted(dias.items())]
    tot = {"estimado_neto": round(sum(x.get("estimado_neto", 0) for x in lista), 2),
           "cobrado_neto": round(sum(x.get("cobrado_neto", 0) for x in lista), 2)}
    return {"mes": base.strftime("%Y-%m"), "desde": d, "hasta": h, "ratio_neto": round(ratio, 4), "dias": lista, "totales": tot}


# ------------------------------------------------------------------ auditoría de aranceles
class TasaIn(BaseModel):
    familia: str
    comision: Optional[float] = None
    tolerancia: float = 0.05


@router.get("/api/tasas")
def tasas(u: dict = Depends(requiere("admin", "supervisor"))):
    with db.conexion() as con:
        return _rows(con, "SELECT * FROM tasas_pactadas ORDER BY familia")


@router.put("/api/tasas")
def guardar_tasa(body: TasaIn, req: Request, u: dict = Depends(requiere("admin"))):
    with db.conexion() as con:
        if body.comision is None:
            con.execute("DELETE FROM tasas_pactadas WHERE familia=?", (body.familia,))
        else:
            if not (0 <= body.comision <= 15 and 0 <= body.tolerancia <= 5):
                raise HTTPException(400, "Tasa fuera de rango")
            con.execute("INSERT OR REPLACE INTO tasas_pactadas (familia, comision, tolerancia, actualizado_en) VALUES (?,?,?,?)",
                        (body.familia, body.comision, body.tolerancia, _ahora()))
    auditar(u["usuario"], ip_de(req), "tasa_pactada", f"{body.familia}={body.comision}")
    return {"ok": True}


def _liquidaciones_con_familia(con, d, h):
    liqs = _rows(con, "SELECT * FROM liquidaciones WHERE fecha_liquidacion BETWEEN ? AND ?", (d, h))
    fams = defaultdict(Counter)
    for r in con.execute("""SELECT nro_liq, detallePago, ABS(IFNULL(importe_payway,0)) imp FROM conciliacion
                            WHERE nro_liq IN (SELECT nro_liq FROM liquidaciones WHERE fecha_liquidacion BETWEEN ? AND ?)
                            AND es_fila_operacion=1""", (d, h)):
        fams[r["nro_liq"]][familia(r["detallePago"])] += r["imp"] or 0
    alis = {}
    for r in con.execute("""SELECT * FROM conciliacion WHERE es_fila_liquidacion=1 AND nro_liq IN
                            (SELECT nro_liq FROM liquidaciones WHERE fecha_liquidacion BETWEEN ? AND ?)""", (d, h)):
        alis[r["nro_liq"]] = dict(r)
    for l in liqs:
        c = fams.get(l["nro_liq"])
        l["familia"] = c.most_common(1)[0][0] if c else "Otra / sin dato"
        l["familias"] = len(c) if c else 0
    return liqs, alis


@router.get("/api/auditoria-aranceles")
def auditoria_aranceles(desde: Optional[str] = None, hasta: Optional[str] = None,
                        u: dict = Depends(requiere("admin", "supervisor"))):
    d, h = _rango(desde, hasta)
    with db.conexion() as con:
        liqs, alis = _liquidaciones_con_familia(con, d, h)
        pact = {r["familia"]: r for r in _rows(con, "SELECT * FROM tasas_pactadas")}
    por_fam = defaultdict(list)
    for l in liqs:
        b = abs(l["pagado"] or 0)
        l["tasa_comision"] = round(abs(l["impret"] or 0) / b * 100, 3) if b else None
        if l["tasa_comision"] is not None and (l["pagado"] or 0) > 0:
            por_fam[l["familia"]].append(l["tasa_comision"])
    habitual = {f: round(median(v), 3) for f, v in por_fam.items() if v}
    hallazgos, filas = [], []
    total_exceso = 0.0
    for l in liqs:
        b = abs(l["pagado"] or 0)
        ref = pact.get(l["familia"])
        tasa_ref = ref["comision"] if ref else habitual.get(l["familia"])
        tol = ref["tolerancia"] if ref else 0.10
        origen = "pactada" if ref else "habitual"
        exceso = 0.0
        estado = "ok"
        # solo se audita la comisión contra una tasa pactada cargada: la "habitual" es informativa
        if ref and l["tasa_comision"] is not None and (l["pagado"] or 0) > 0 and l["tasa_comision"] > tasa_ref + tol:
            exceso = round(b * (l["tasa_comision"] - tasa_ref) / 100, 2)
            estado = "comision_alta"
            total_exceso += exceso
            hallazgos.append({"nro_liq": l["nro_liq"], "tipo": "Comisión mayor a la " + origen,
                              "detalle": f"{l['tasa_comision']:.2f} % contra {tasa_ref:.2f} % ({l['familia']})".replace(".", ","), "importe": exceso})
        # retenciones de IIBB: importe informado contra bruto x alícuota
        r = alis.get(l["nro_liq"])
        if r and b:
            com, cuo = abs(r.get("impret") or 0), abs(r.get("costo_cuoemi") or 0)
            # Payway puede calcular la retención sobre el bruto o sobre el bruto neto de comisión (+ IVA) y costo de cuotas
            bases = [b, b - com * 1.21, b - (com + cuo) * 1.21, b - com - cuo]
            for i in ("", "2", "3", "4", "5", "6"):
                ali, ret = r.get("ali_ingbru" + i), r.get("ret_ingbru" + i)
                if ali and ret is not None and ali > 0:
                    esperado = round(b * ali / 100, 2)
                    # se marca solo si retuvieron MÁS que la alícuota sobre el bruto completo (la base nunca puede ser mayor)
                    if abs(ret) - esperado > 2.0 and min(abs(abs(ret) - x * ali / 100) for x in bases) > 2.0:
                        estado = "revisar" if estado == "ok" else estado
                        hallazgos.append({"nro_liq": l["nro_liq"], "tipo": "Retención de IIBB mayor a la alícuota",
                                          "detalle": f"alícuota {str(ali).replace('.', ',')} %: esperado {_p(esperado)}, informado {_p(abs(ret))}",
                                          "importe": round(abs(ret) - esperado, 2)})
        if l["dif_cierre"] is not None and abs(l["dif_cierre"]) >= 0.01:
            estado = "revisar"
            hallazgos.append({"nro_liq": l["nro_liq"], "tipo": "Liquidación que no cierra",
                              "detalle": "bruto − descuentos ≠ neto", "importe": l["dif_cierre"]})
        filas.append({"nro_liq": l["nro_liq"], "fecha_liquidacion": l["fecha_liquidacion"], "familia": l["familia"],
                      "bruto": l["pagado"], "comision": l["impret"], "tasa_comision": l["tasa_comision"],
                      "tasa_referencia": tasa_ref, "origen_referencia": origen, "exceso": exceso, "estado": estado})
    resumen = []
    for f, v in sorted(por_fam.items()):
        resumen.append({"familia": f, "liquidaciones": len(v), "tasa_habitual": habitual.get(f),
                        "tasa_minima": round(min(v), 3), "tasa_maxima": round(max(v), 3),
                        "pactada": pact[f]["comision"] if f in pact else None})
    return {"desde": d, "hasta": h, "resumen": resumen, "hallazgos": hallazgos, "liquidaciones": filas,
            "exceso_total": round(total_exceso, 2), "hay_pactadas": bool(pact), "familias_conocidas": ["Visa crédito", "Visa débito", "Mastercard crédito", "Mastercard débito"]}


# ------------------------------------------------------------------ costo por medio de pago
@router.get("/api/costos-medio-pago")
def costos_medio_pago(desde: Optional[str] = None, hasta: Optional[str] = None,
                      u: dict = Depends(requiere("admin", "supervisor"))):
    """Costo estimado por medio de pago. Cada liquidación reparte sus descuentos entre sus operaciones:
    el costo de cuotas solo entre las operaciones en cuotas, y el resto (comisión e impuestos) entre todas,
    en proporción al importe."""
    d, h = _rango(desde, hasta)
    with db.conexion() as con:
        base = {r["nro_liq"]: dict(r) for r in con.execute("""
            SELECT nro_liq, SUM(ABS(IFNULL(importe_payway,0))) sabs,
                   SUM(CASE WHEN IFNULL(cuotas,0) > 1 THEN ABS(IFNULL(importe_payway,0)) ELSE 0 END) scuo
            FROM conciliacion WHERE es_fila_operacion=1 AND nro_liq IS NOT NULL GROUP BY nro_liq""")}
        liqs = {r["nro_liq"]: dict(r) for r in con.execute(
            "SELECT nro_liq, total_descuentos, costo_cuoemi, impret, cargos FROM liquidaciones")}
        filas = _rows(con, """SELECT nro_liq, detallePago, CAST(IFNULL(cuotas,0) AS INTEGER) cuotas, ABS(importe_payway) imp
                FROM conciliacion WHERE fecha_base BETWEEN ? AND ? AND es_fila_operacion=1 AND tipo_operacion='Venta'
                AND nro_liq IS NOT NULL AND importe_payway IS NOT NULL""", (d, h))
    g = defaultdict(lambda: {"operaciones": 0, "importe": 0.0, "costo": 0.0, "retenciones": 0.0})
    for r in filas:
        l, b = liqs.get(r["nro_liq"]), base.get(r["nro_liq"])
        if not l or not b or not b["sabs"]:
            continue
        cuo = abs(l["costo_cuoemi"] or 0)
        comision = abs(l["impret"] or 0) + abs(l["cargos"] or 0)
        retenciones = max(abs(l["total_descuentos"] or 0) - cuo - comision, 0)
        imp = r["imp"] or 0
        costo = imp * comision / b["sabs"]
        g_ret = imp * retenciones / b["sabs"]
        if cuo:
            if b["scuo"]:
                costo += (imp * cuo / b["scuo"]) if r["cuotas"] > 1 else 0
            else:
                costo += imp * cuo / b["sabs"]
        k = (familia(r["detallePago"]), r["cuotas"] if r["cuotas"] > 1 else 1)
        g[k]["operaciones"] += 1
        g[k]["importe"] += imp
        g[k]["costo"] += costo
        g[k]["retenciones"] += g_ret
    pct = lambda a, b: round(a / b * 100, 3) if b else None
    out = [{"familia": f, "cuotas": c, "operaciones": v["operaciones"], "importe": round(v["importe"], 2),
            "costo": round(v["costo"], 2), "tasa": pct(v["costo"], v["importe"]),
            "retenciones": round(v["retenciones"], 2), "tasa_retenciones": pct(v["retenciones"], v["importe"])}
           for (f, c), v in g.items()]
    out.sort(key=lambda x: -x["importe"])
    tot_i = sum(x["importe"] for x in out)
    tot_c = sum(x["costo"] for x in out)
    tot_r = sum(x["retenciones"] for x in out)
    return {"desde": d, "hasta": h, "filas": out, "totales": {"importe": round(tot_i, 2), "costo": round(tot_c, 2),
            "tasa": pct(tot_c, tot_i), "retenciones": round(tot_r, 2), "tasa_retenciones": pct(tot_r, tot_i)}}


# ------------------------------------------------------------------ casos
class CasoIn(BaseModel):
    orderIdgral: str
    tipo_operacion: Optional[str] = ""
    localizador: Optional[str] = ""
    motivo: Optional[str] = ""
    importe: Optional[float] = None
    responsable: Optional[str] = ""
    nota: Optional[str] = ""


class CasoUpd(BaseModel):
    estado: Optional[str] = None
    responsable: Optional[str] = None
    nota: Optional[str] = None
    resuelto_por: Optional[str] = None


ESTADOS_CASO = ("Pendiente", "En reclamo", "Resuelto")
# v37: quien resolvio el caso. Puede no ser quien respondio (Contact Center consulta y decide la empresa o Payway).
MOTIVO_CONTACT = "Revisión Contact Center"


def resueltos_por():
    return ["Contact Center", config.EMPRESA_NOMBRE, "Payway", "Otro"]


@router.get("/api/casos")
def casos(estado: Optional[str] = None, u: dict = Depends(usuario_actual)):
    w, p = "", []
    if estado:
        w, p = "WHERE estado=?", [estado]
    with db.conexion() as con:
        filas = _rows(con, f"SELECT * FROM casos {w} ORDER BY CASE estado WHEN 'Pendiente' THEN 0 WHEN 'En reclamo' THEN 1 ELSE 2 END, actualizado_en DESC LIMIT 500", p)
        conteo = _rows(con, "SELECT estado, COUNT(*) n, ROUND(SUM(IFNULL(importe,0)),2) importe FROM casos GROUP BY 1")
    return {"filas": filas, "conteo": conteo}


@router.get("/api/casos/{cid}")
def caso(cid: int, u: dict = Depends(usuario_actual)):
    with db.conexion() as con:
        c = con.execute("SELECT * FROM casos WHERE id=?", (cid,)).fetchone()
        if not c:
            raise HTTPException(404, "No existe")
        notas = _rows(con, "SELECT * FROM casos_notas WHERE caso_id=? ORDER BY id DESC", (cid,))
    return {"caso": dict(c), "notas": notas}


@router.get("/api/casos-por-operacion")
def caso_por_operacion(orderIdgral: str, tipo: str = "", u: dict = Depends(usuario_actual)):
    with db.conexion() as con:
        c = con.execute("SELECT * FROM casos WHERE case_key=?", (f"{orderIdgral}|{tipo}",)).fetchone()
        if not c:
            return {"caso": None, "notas": []}
        notas = _rows(con, "SELECT * FROM casos_notas WHERE caso_id=? ORDER BY id DESC", (c["id"],))
    return {"caso": dict(c), "notas": notas}


@router.post("/api/casos")
def crear_caso(body: CasoIn, req: Request, u: dict = Depends(requiere("admin", "supervisor"))):
    key = f"{body.orderIdgral}|{body.tipo_operacion or ''}"
    with db.conexion() as con:
        if con.execute("SELECT 1 FROM casos WHERE case_key=?", (key,)).fetchone():
            raise HTTPException(409, "Esa operación ya tiene un caso abierto")
        cur = con.execute("""INSERT INTO casos (case_key, orderIdgral, tipo_operacion, localizador, motivo, estado, responsable,
                importe, creado_en, creado_por, actualizado_en) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                          (key, body.orderIdgral, body.tipo_operacion, body.localizador, (body.motivo or "")[:200], "Pendiente",
                           (body.responsable or u["usuario"])[:60], body.importe, _ahora(), u["usuario"], _ahora()))
        con.execute("INSERT INTO casos_notas (caso_id, fecha, usuario, estado, texto) VALUES (?,?,?,?,?)",
                    (cur.lastrowid, _ahora(), u["usuario"], "Pendiente", (body.nota or "Caso abierto")[:2000]))
    auditar(u["usuario"], ip_de(req), "caso_creado", key)
    return {"ok": True, "id": cur.lastrowid}


@router.patch("/api/casos/{cid}")
def editar_caso(cid: int, body: CasoUpd, req: Request, u: dict = Depends(requiere("admin", "supervisor"))):
    if body.estado and body.estado not in ESTADOS_CASO:
        raise HTTPException(400, "Estado inválido")
    with db.conexion() as con:
        c = con.execute("SELECT * FROM casos WHERE id=?", (cid,)).fetchone()
        if not c:
            raise HTTPException(404, "No existe")
        estado = body.estado or c["estado"]
        resp = (body.responsable if body.responsable is not None else (c["responsable"] or ""))[:60]
        rpor = (body.resuelto_por or "").strip() or None
        if rpor and rpor not in resueltos_por():
            raise HTTPException(400, "Elegí quién lo resolvió de la lista")
        if estado == "Resuelto" and c["estado"] != "Resuelto" and c["motivo"] == MOTIVO_CONTACT and not rpor:
            raise HTTPException(400, "Indicá quién lo resolvió: quien respondió no siempre es quien decide")
        if estado != "Resuelto":
            rpor = None
        elif not rpor:
            rpor = c["resuelto_por"] if "resuelto_por" in c.keys() else None
        con.execute("UPDATE casos SET estado=?, responsable=?, resuelto_por=?, actualizado_en=? WHERE id=?",
                    (estado, resp, rpor, _ahora(), cid))
        texto = (body.nota or "").strip()
        if rpor and estado == "Resuelto" and c["estado"] != "Resuelto":
            texto = (texto + " · " if texto else "") + f"Resuelto por: {rpor}"
        if texto or estado != c["estado"]:
            con.execute("INSERT INTO casos_notas (caso_id, fecha, usuario, estado, texto) VALUES (?,?,?,?,?)",
                        (cid, _ahora(), u["usuario"], estado, texto[:2000] or f"Estado: {estado}"))
    auditar(u["usuario"], ip_de(req), "caso_editado", f"id={cid} {estado}")
    return {"ok": True}


# ------------------------------------------------------------------ reclamo a Payway
RECLAMO_COLS = ["fecha_venta", "localizador", "orderIdgral", "boleto", "tipo", "tarjeta", "autorizacion", "cupon",
                "terminal", "cuotas", "importe", "estado", "dias_sin_presentar"]


def _filas_reclamo(con, tipo, dias_min, desde, hasta):
    hoy = date.today()
    lim = (hoy - timedelta(days=dias_min)).isoformat()
    if tipo == "diferencias":
        cond = "estado_conciliacion IN ('DIF_IMPORTE','DIF_FECHA','DUPLICADO')"
    else:
        cond = "estado_conciliacion = 'SOLO_VENTA'"
    filas = _rows(con, f"""SELECT fechaVenta, localizador, orderIdgral, Boletos, tipo_operacion, NroTarj, autTarj, cuponTarj,
            tidVenta, cuotas, importeCobrado, estado_conciliacion, fecha_base FROM conciliacion
            WHERE {cond} AND fecha_base BETWEEN ? AND ? AND fecha_base <= ? ORDER BY fecha_base, orderIdgral""",
                  (desde, hasta, lim))
    out = []
    for r in filas:
        dias = (hoy - date.fromisoformat(r["fecha_base"])).days if r["fecha_base"] else None
        out.append([r["fechaVenta"], r["localizador"], r["orderIdgral"], r["Boletos"], r["tipo_operacion"], r["NroTarj"],
                    r["autTarj"], r["cuponTarj"], r["tidVenta"], r["cuotas"], r["importeCobrado"], r["estado_conciliacion"], dias])
    return out


@router.get("/api/reclamo")
def reclamo_preview(tipo: str = "no_presentadas", dias_min: int = 3, desde: Optional[str] = None, hasta: Optional[str] = None,
                    u: dict = Depends(requiere("admin", "supervisor"))):
    d, h = _rango(desde, hasta, 179)
    with db.conexion() as con:
        filas = _filas_reclamo(con, tipo, max(0, dias_min), d, h)
    total = round(sum(f[10] or 0 for f in filas), 2)
    ops = len({f[2] for f in filas})
    titulo = "ventas no presentadas" if tipo != "diferencias" else "operaciones con diferencias"
    pesos = "$ " + f"{total:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    fd, fh = date.fromisoformat(d).strftime("%d/%m/%Y"), date.fromisoformat(h).strftime("%d/%m/%Y")
    texto = (f"Asunto: {config.EMPRESA_NOMBRE} - Reclamo por {titulo}\n\n"
             f"Estimados:\n\nLes enviamos el detalle de {ops} operaciones ({len(filas)} boletos) por un total de "
             f"{pesos} que figuran como {titulo} entre el {fd} y el {fh}"
             + (f", con más de {dias_min} días desde la venta" if tipo != "diferencias" else "")
             + ".\nAdjuntamos el archivo con fecha, tarjeta (enmascarada), autorización, cupón, terminal e importe de cada una.\n\n"
               f"Les pedimos verificar su presentación y liquidación.\n\nSaludos,\n{config.EMPRESA_NOMBRE}")
    return {"desde": d, "hasta": h, "operaciones": ops, "boletos": len(filas), "total": total, "texto": texto,
            "muestra": [dict(zip(RECLAMO_COLS, f)) for f in filas[:20]]}


@router.get("/api/reclamo.csv")
def reclamo_csv(req: Request, tipo: str = "no_presentadas", dias_min: int = 3, desde: Optional[str] = None,
                hasta: Optional[str] = None, u: dict = Depends(requiere("admin", "supervisor"))):
    d, h = _rango(desde, hasta, 179)
    with db.conexion() as con:
        filas = _filas_reclamo(con, tipo, max(0, dias_min), d, h)
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(RECLAMO_COLS)
    for f in filas:
        w.writerow([security.celda_csv(v) for v in f])
    auditar(u["usuario"], ip_de(req), "reclamo_exportado", f"{tipo} {d}..{h} filas={len(filas)}")
    return StreamingResponse(iter(["\ufeff" + buf.getvalue()]), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="reclamo_payway_{tipo}_{d}_{h}.csv"'})


# ------------------------------------------------------------------ conciliación bancaria
class BancoIn(BaseModel):
    archivo: str
    filas: list
    primero: bool = True


@router.post("/api/banco/importar")
def banco_importar(body: BancoIn, req: Request, u: dict = Depends(requiere("admin", "supervisor"))):
    if len(body.filas) > 5000:
        raise HTTPException(400, "Máximo 5.000 renglones por envío")
    nombre = (body.archivo or "extracto")[:120]
    validas = []
    for f in body.filas:
        try:
            fe = date.fromisoformat(str(f.get("fecha"))[:10]).isoformat()
            imp = round(float(f.get("importe")), 2)
        except (TypeError, ValueError):
            continue
        validas.append((fe, imp, str(f.get("descripcion") or "")[:250], nombre, _ahora(), u["usuario"]))
    with db.conexion() as con:
        if body.primero and con.execute("SELECT 1 FROM banco_movimientos WHERE archivo=? LIMIT 1", (nombre,)).fetchone():
            raise HTTPException(409, f"El archivo {nombre} ya está cargado. Si querés reemplazarlo, borralo primero en Extractos cargados.")
        con.executemany("INSERT INTO banco_movimientos (fecha, importe, descripcion, archivo, cargado_en, cargado_por) VALUES (?,?,?,?,?,?)", validas)
    auditar(u["usuario"], ip_de(req), "banco_importado", f"{nombre} filas={len(validas)}")
    return {"ok": True, "cargadas": len(validas), "descartadas": len(body.filas) - len(validas)}


@router.delete("/api/banco/archivo")
def banco_borrar(archivo: str, req: Request, u: dict = Depends(requiere("admin"))):
    with db.conexion() as con:
        n = con.execute("DELETE FROM banco_movimientos WHERE archivo=?", (archivo,)).rowcount
    auditar(u["usuario"], ip_de(req), "banco_borrado", f"{archivo} filas={n}")
    return {"ok": True, "borradas": n}


@router.get("/api/banco")
def banco(desde: Optional[str] = None, hasta: Optional[str] = None, tolerancia: float = 1.0,
          u: dict = Depends(requiere("admin", "supervisor"))):
    d, h = _rango(desde, hasta)
    d_ext = (date.fromisoformat(d) - timedelta(days=2)).isoformat()
    h_ext = (date.fromisoformat(h) + timedelta(days=5)).isoformat()
    with db.conexion() as con:
        liqs = _rows(con, "SELECT nro_liq, fecha_de_pago, neto, pagado FROM liquidaciones WHERE fecha_de_pago BETWEEN ? AND ? AND neto > 0 ORDER BY fecha_de_pago", (d, h))
        movs = _rows(con, "SELECT * FROM banco_movimientos WHERE fecha BETWEEN ? AND ? ORDER BY fecha", (d_ext, h_ext))
        archivos = _rows(con, "SELECT archivo, COUNT(*) filas, MIN(fecha) desde, MAX(fecha) hasta, MAX(cargado_en) cargado FROM banco_movimientos GROUP BY 1 ORDER BY 5 DESC")
    usados = set()
    conciliadas, sin_acreditar = [], []
    for l in liqs:
        if l["neto"] is None or not l["fecha_de_pago"]:
            continue
        fp = date.fromisoformat(l["fecha_de_pago"])
        cand = [m for m in movs if m["id"] not in usados and abs(m["importe"] - l["neto"]) <= tolerancia
                and -1 <= (date.fromisoformat(m["fecha"]) - fp).days <= 3]
        if cand:
            m = min(cand, key=lambda m: (abs((date.fromisoformat(m["fecha"]) - fp).days), abs(m["importe"] - l["neto"])))
            usados.add(m["id"])
            conciliadas.append({**l, "fecha_banco": m["fecha"], "importe_banco": m["importe"], "descripcion": m["descripcion"]})
        else:
            sin_acreditar.append(l)
    sin_liq = [m for m in movs if m["id"] not in usados and d <= m["fecha"] <= h and m["importe"] > 0]
    return {"desde": d, "hasta": h, "archivos": archivos, "conciliadas": conciliadas, "sin_acreditar": sin_acreditar,
            "creditos_sin_liquidacion": sin_liq[:500],
            "totales": {"liquidaciones": len([l for l in liqs if l["neto"] is not None]), "conciliadas": len(conciliadas),
                        "sin_acreditar": len(sin_acreditar), "importe_sin_acreditar": round(sum(l["neto"] or 0 for l in sin_acreditar), 2),
                        "movimientos": len(movs)}}


# ------------------------------------------------------------------ alertas diarias
def _cfg(con, clave, defecto=""):
    r = con.execute("SELECT valor FROM config WHERE clave=?", (clave,)).fetchone()
    return r["valor"] if r else defecto


def armar_alerta(dia: Optional[date] = None):
    """La alerta va a PLUSMAR: siempre con su alcance (v23), también la vista previa y la prueba que lanza un Admin."""
    with db.vista_plusmar():
        return _armar_alerta(dia)


def _armar_alerta(dia: Optional[date] = None):
    ayer = (dia or date.today()) - timedelta(days=1)
    with db.conexion() as con:
        cob = dict(con.execute("SELECT COUNT(*) n, ROUND(SUM(neto),2) neto, ROUND(SUM(pagado),2) bruto FROM liquidaciones WHERE fecha_de_pago=?",
                               (ayer.isoformat(),)).fetchone())
        lim = (date.today() - timedelta(days=config.PLAZO_PRESENTACION_DIAS)).isoformat()  # v38: antes 3 días
        lim_dev = (date.today() - timedelta(days=config.PLAZO_DEVOLUCION_DIAS)).isoformat()  # v39: plazo de devoluciones
        sinp = dict(con.execute("""SELECT COUNT(DISTINCT op_key) n, ROUND(SUM(IFNULL(importeCobrado,0)),2) imp, MIN(fecha_base) desde
                FROM conciliacion WHERE estado_conciliacion='SOLO_VENTA'
                  AND ((IFNULL(tipo_operacion,'') <> 'Devolucion' AND fecha_base <= ?) OR (tipo_operacion = 'Devolucion' AND fecha_base <= ?))
                  AND fecha_base >= ?""",
                                (lim, lim_dev, (date.today() - timedelta(days=60)).isoformat())).fetchone())
        dif = dict(con.execute("""SELECT COUNT(DISTINCT op_key) n FROM conciliacion
                WHERE estado_conciliacion IN ('DIF_IMPORTE','DIF_FECHA','DUPLICADO','SOLO_PAYWAY') AND fecha_base >= ?""",
                               ((date.today() - timedelta(days=60)).isoformat(),)).fetchone())
        liq_mal = con.execute("SELECT COUNT(*) FROM liquidaciones WHERE dif_cierre IS NOT NULL AND ABS(dif_cierre) >= 0.01").fetchone()[0]
        rev = (con.execute(f"SELECT COUNT(*) FROM contracargos WHERE primera_vez >= ? AND {NO_REINTEGRO}", (ayer.isoformat(),)).fetchone()[0]
               if config.MOD_CONTRACARGOS else None)
        casos = con.execute("SELECT COUNT(*) FROM casos WHERE estado != 'Resuelto'").fetchone()[0]
        ult = con.execute("SELECT estado, fin, mensaje_ventas FROM corridas ORDER BY id DESC LIMIT 1").fetchone()
    ctl_fuera, ctl_dias = None, None
    if config.MOD_VENTAS:
        from .ventas import calcular_control
        try:
            ctl = calcular_control((date.today() - timedelta(days=30)).isoformat(), (date.today() - timedelta(days=2)).isoformat())
            ctl_fuera = next(c for c in ctl["chequeos"] if c["id"] == "fuera")["cantidad"]
            ctl_dias = len(ctl["dias_faltantes"])
        except Exception:  # noqa: BLE001
            ctl_fuera, ctl_dias = None, None
    f = lambda v: "$ " + f"{v or 0:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    items = [
        ("Cobrado ayer", f"{f(cob['neto'])} neto en {cob['n']} liquidaciones" if cob["n"] else "Sin liquidaciones pagadas ayer", "ok"),
        (f"Ventas sin presentar con {config.PLAZO_PRESENTACION_DIAS} días o más", f"{sinp['n']} operaciones por {f(sinp['imp'])}" if sinp["n"] else "Ninguna", "warn" if sinp["n"] else "ok"),
        ("Operaciones con diferencias o solo en Payway (60 días)", f"{dif['n']}", "warn" if dif["n"] else "ok"),
        ("Liquidaciones que no cierran", f"{liq_mal}", "bad" if liq_mal else "ok"),
        ("Nuevos valores en revisión", f"{rev}", "warn" if rev else "ok"),
        ("Casos abiertos", f"{casos}", "warn" if casos else "ok"),
        ("Última sincronización", f"{ult['estado']} — {ult['fin']}" if ult else "sin datos", "bad" if ult and ult["estado"] != "ok" else "ok"),
        ("Control de venta (30 días)", "sin datos" if ctl_fuera is None else
         f"{ctl_fuera} boletos con tarjeta fuera de la conciliación · {ctl_dias} días sin venta cargada"
         + (f" · {ult['mensaje_ventas']}" if ult and ult["mensaje_ventas"] else ""),
         "ok" if (ctl_fuera == 0 and ctl_dias == 0 and not (ult and ult["mensaje_ventas"])) else "warn"),
    ]
    # v27: los renglones de módulos que la instancia no usa no van en el mail
    if not config.MOD_CONTRACARGOS:
        items = [i for i in items if i[0] != "Nuevos valores en revisión"]
    if not config.MOD_VENTAS:
        items = [i for i in items if i[0] != "Control de venta (30 días)"]
    # v34: liquidaciones con ítems que el conciliador no reconoce -> hay que pasarlas contra el resumen de Payway
    nuevos = []
    if config.MOD_DESGLOSE:
        try:
            from .desglose import items_nuevos
            nuevos = items_nuevos(7)
        except Exception as ex:  # noqa: BLE001
            nuevos = [{"comercio": "", "etiqueta": "", "nro_liq": "", "fecha_pago": "", "concepto": f"No se pudo revisar: {str(ex)[:120]}", "importe": None}]
        n_liq = len({(x["comercio"], x["nro_liq"]) for x in nuevos})
        items.insert(0, ("Ítems nuevos en liquidaciones (últimos 7 días)",
                         f"{n_liq} liquidaciones para pasar contra el resumen de Payway" if nuevos else "Ninguno", "bad" if nuevos else "ok"))
    html = html_alerta(items, ayer, cob, nuevos)
    texto = "\n".join(f"- {a}: {b}" for a, b, _ in items)
    if nuevos:
        texto = ("PASAR LA LIQUIDACION DE PAYWAY: SE ENCONTRARON ITEMS NUEVOS\n"
                 + "\n".join(f"  * {x['etiqueta']} liq. {x['nro_liq']} pago {_fdma(x['fecha_pago'])}: {x['concepto']}"
                              + (f" ({f(x['importe'])})" if x["importe"] is not None else "") for x in nuevos[:50]) + "\n\n" + texto)
    asunto = f"Conciliador {config.EMPRESA_NOMBRE} - resumen {date.today().strftime('%d/%m/%Y')}"
    if nuevos:
        asunto = f"[ÍTEMS NUEVOS EN LIQUIDACIONES] {asunto}"
    return {"asunto": asunto, "html": html, "texto": texto,
            "items": [{"titulo": a, "valor": b, "nivel": c} for a, b, c in items], "items_nuevos": nuevos}


def _fdma(v):
    return f"{v[8:10]}/{v[5:7]}/{v[:4]}" if v and len(v) >= 10 else (v or "")


def html_nuevos(nuevos):
    """v34: bloque en rojo al principio del mail: liquidaciones con ítems que el conciliador no reconoce."""
    from . import correo_html as H
    filas = "".join(
        f"<tr><td style='padding:6px 8px;border-bottom:1px solid #fecaca;white-space:nowrap'>{H.e(_fdma(x['fecha_pago']))}</td>"
        f"<td style='padding:6px 8px;border-bottom:1px solid #fecaca'>{H.e(x['etiqueta'] or '')}</td>"
        f"<td style='padding:6px 8px;border-bottom:1px solid #fecaca'>{H.e(x['nro_liq'] or '')}</td>"
        f"<td style='padding:6px 8px;border-bottom:1px solid #fecaca'>{H.e(x['concepto'])}</td>"
        f"<td style='padding:6px 8px;border-bottom:1px solid #fecaca;text-align:right'>{H.pesos(x['importe']) if x['importe'] is not None else ''}</td></tr>"
        for x in nuevos[:50])
    mas = f"<div style='margin-top:6px;color:#991b1b'>… y {len(nuevos) - 50} más (ver el Desglose impositivo)</div>" if len(nuevos) > 50 else ""
    return ("<table width='100%' cellpadding='0' cellspacing='0' style='margin:14px 0'><tr><td style='border:2px solid #dc2626;"
            "border-radius:16px;background:#fef2f2;padding:20px 22px'>"
            "<div style='font-size:20px;font-weight:800;color:#dc2626;margin-bottom:6px'>⚠ Pasar la liquidación de Payway: se encontraron ítems nuevos</div>"
            "<div style='font-size:15px;color:#991b1b;margin-bottom:12px'>Estas liquidaciones traen importes o conceptos que el conciliador no "
            "reconoce. Hay que compararlas con el resumen de Payway antes de imputarlas; si es un concepto nuevo, avisar para mapearlo.</div>"
            "<table width='100%' cellpadding='0' cellspacing='0' style='font-size:14px;color:#7f1d1d'><tr>"
            "<th align='left' style='padding:6px 8px'>Pago</th><th align='left' style='padding:6px 8px'>Comercio</th>"
            "<th align='left' style='padding:6px 8px'>Liquidación</th><th align='left' style='padding:6px 8px'>Qué trae</th>"
            "<th align='right' style='padding:6px 8px'>Importe</th></tr>" + filas + "</table>" + mas + "</td></tr></table>")


def html_alerta(items, ayer, cob, nuevos=None):
    """Mail diario con el formato del conciliador: indicadores, pendientes, próximos cobros y venta de ayer."""
    from . import correo_html as H
    from . import main as M
    from . import ventas as V
    adm = {"usuario": "alerta", "nombre": "Alerta", "rol": "admin"}
    hoy = date.today()
    # próximos 7 días de cobro estimado (calendario)
    prox = []
    for m in sorted({hoy.strftime("%Y-%m"), (hoy + timedelta(days=7)).strftime("%Y-%m")}):
        try:
            prox += [x for x in calendario(mes=m, u=adm)["dias"] if hoy.isoformat() <= x["fecha"] <= (hoy + timedelta(days=7)).isoformat()]
        except Exception:  # noqa: BLE001
            pass
    prox.sort(key=lambda x: x["fecha"])
    por_cobrar = sum(x.get("estimado_neto") or 0 for x in prox)
    va = None
    if config.MOD_VENTAS:
        try:
            va = V.resto(desde=ayer.isoformat(), hasta=ayer.isoformat(), alcance="todo", medio=None, estado=None, q=None,
                         pagina=1, por_pagina=10, u=adm)
        except Exception:  # noqa: BLE001
            va = None
    try:
        km = M.kpis(desde=hoy.replace(day=1).isoformat(), hasta=hoy.isoformat(), estado=None, estado_pago=None, tipo=None, u=adm)["totales"]
    except Exception:  # noqa: BLE001
        km = {}
    k = [("Cobrado ayer", H.pesos(cob["neto"]), f"neto en {cob['n']} liquidaciones" if cob["n"] else "sin liquidaciones pagadas", "ok"),
         ("Por cobrar próximos 7 días", H.pesos(por_cobrar), "neto estimado según Payway", "info"),
         ("Conciliado del mes", H.pct(km.get("pct_conciliado")), f"venta conciliable {H.pesos(km.get('venta_bruta'))}", "ok")]
    if va:
        t = va["totales"]
        k += [(f"Venta {config.EMPRESA_NOMBRE} de ayer", H.pesos(t["importe"]), f"{H.num(t['boletos'])} boletos", None),
              ("Pasa por la conciliación", H.pesos(t["conciliado"]), f"{H.num(t['boletos_conciliado'])} boletos", "ok"),
              ("Resto de la venta", H.pesos(t["resto"]), f"{H.num(t['boletos_resto'])} boletos · {H.pct(t['pct_resto'], 1)}", "info")]
    cuerpo = html_nuevos(nuevos) if nuevos else ""
    cuerpo += H.kpis(k, 3)
    cuerpo += H.tarjeta("Para revisar hoy", H.tabla(["Control", "Estado"], [[H.e(a), H.pill(b, c)] for a, b, c in items]),
                        "Lo que conviene mirar en el conciliador.")
    cuerpo += H.tarjeta("Próximos cobros estimados", H.tabla(
        ["Día", "Neto estimado", "Bruto", "Operaciones"],
        [[x["fecha"][8:10] + "/" + x["fecha"][5:7], H.pesos(x.get("estimado_neto")), H.pesos(x.get("estimado_bruto")),
          H.num(x.get("estimado_operaciones"))] for x in prox if x.get("estimado_neto")], derecha=(1, 2, 3)),
        "Lo presentado y pendiente, según la fecha estimada de pago de Payway.")
    if va and va["por_medio"]:
        cuerpo += H.tarjeta("Venta de ayer por medio de pago", H.barras(
            [(m["medio"], m["importe"], "#10b981" if m["conciliado"] else "#7c3aed") for m in va["por_medio"]]),
            "Verde: pasa por la conciliación Payway. Violeta: resto de la venta.")
    return H.pagina("Resumen diario", f"{hoy.strftime('%d/%m/%Y')} · datos de ayer {ayer.strftime('%d/%m/%Y')}", cuerpo, config.URL_PUBLICA)


def smtp_listo():
    return bool(config.SMTP_HOST and config.SMTP_USER and config.SMTP_PASS and config.SMTP_FROM)


def enviar_correo(dest, asunto, html, texto):
    if not smtp_listo():
        raise RuntimeError("El correo no está configurado (faltan datos SMTP en el .env).")
    if not dest:
        raise RuntimeError("No hay destinatarios cargados.")
    msg = MIMEMultipart("alternative")
    msg["Subject"], msg["From"], msg["To"] = asunto, config.SMTP_FROM, ", ".join(dest)
    msg.attach(MIMEText(texto, "plain", "utf-8"))
    msg.attach(MIMEText(html, "html", "utf-8"))
    with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=30) as s:
        s.starttls(context=ssl.create_default_context())
        s.login(config.SMTP_USER, config.SMTP_PASS)
        s.sendmail(config.SMTP_FROM, dest, msg.as_string())
    return dest


def destinatarios(clave):
    with db.conexion() as con:
        return [x.strip() for x in _cfg(con, clave).split(",") if x.strip()]


def avisar_transportistas_pendientes():
    """Manda un mail por cada tanda de transportistas nuevos pendientes (una sola vez por transportista)."""
    with db.conexion() as con:
        pend = _rows(con, """SELECT t.idTransportista, t.primera_vez,
                (SELECT COUNT(*) FROM ventas_plusmar v WHERE v.idTransportista = t.idTransportista) boletos,
                (SELECT ROUND(SUM(importeCobrado),2) FROM ventas_plusmar v WHERE v.idTransportista = t.idTransportista) importe,
                (SELECT GROUP_CONCAT(DISTINCT SUBSTR(idUnicoAmph,1,3)) FROM ventas_plusmar v WHERE v.idTransportista = t.idTransportista) prefijos
                FROM transportistas_plusmar t WHERE t.estado = 'pendiente' AND t.avisado = 0""")
    if not pend:
        return 0
    dest = destinatarios("alertas_destinatarios")
    if not (smtp_listo() and dest):
        return 0
    filas = "".join(f"<tr><td style='padding:6px 10px'>{p['idTransportista']}</td><td style='padding:6px 10px'>{p['prefijos'] or '—'}</td>"
                    f"<td style='padding:6px 10px'>{p['primera_vez']}</td><td style='padding:6px 10px'>{p['boletos']}</td>"
                    f"<td style='padding:6px 10px'>{_p(p['importe'])}</td></tr>" for p in pend)
    html = (f"<div style='font-family:Segoe UI,Arial,sans-serif;max-width:640px'><h2 style='color:#B45309'>Transportista nuevo a confirmar</h2>"
            f"<p>El conciliador detectó transportistas nuevos con venta por el comercio {config.EMPRESA_NOMBRE}. Su venta <b>no se muestra</b> "
            f"hasta que un Admin confirme en el módulo <b>Control</b> si son de {config.EMPRESA_NOMBRE}.</p>"
            f"<table style='border-collapse:collapse;font-size:14px' border='1'><tr><th>Transportista</th><th>Prefijo AMPHORA</th>"
            f"<th>Primera venta</th><th>Boletos</th><th>Importe</th></tr>{filas}</table>"
            f"<p><a href='{config.URL_PUBLICA}'>Abrir el conciliador</a></p></div>")
    texto = "Transportistas nuevos pendientes de confirmar: " + ", ".join(str(p["idTransportista"]) for p in pend)
    enviar_correo(dest, f"Conciliador {config.EMPRESA_NOMBRE} - transportista nuevo a confirmar", html, texto)
    with db.conexion() as con:
        con.executemany("UPDATE transportistas_plusmar SET avisado=1 WHERE idTransportista=?", [(p["idTransportista"],) for p in pend])
    return len(pend)


def enviar_alerta(destinatarios=None):
    if not (config.SMTP_HOST and config.SMTP_USER and config.SMTP_PASS and config.SMTP_FROM):
        raise RuntimeError("El correo no está configurado (faltan datos SMTP en el .env).")
    with db.conexion() as con:
        dest = destinatarios or [x.strip() for x in _cfg(con, "alertas_destinatarios").split(",") if x.strip()]
    if not dest:
        raise RuntimeError("No hay destinatarios cargados.")
    a = armar_alerta()
    return enviar_correo(dest, a["asunto"], a["html"], a["texto"])


class AlertasCfg(BaseModel):
    destinatarios: str = ""
    activo: bool = True


@router.get("/api/alertas")
def alertas(u: dict = Depends(requiere("admin"))):
    with db.conexion() as con:
        cfg = {"destinatarios": _cfg(con, "alertas_destinatarios"), "activo": _cfg(con, "alertas_activo", "1") == "1",
               "ultimo_envio": _cfg(con, "alertas_ultimo_envio"), "ultimo_error": _cfg(con, "alertas_ultimo_error")}
    cfg["smtp_configurado"] = bool(config.SMTP_HOST and config.SMTP_USER and config.SMTP_PASS and config.SMTP_FROM)
    cfg["vista_previa"] = armar_alerta()
    return cfg


@router.put("/api/alertas")
def guardar_alertas(body: AlertasCfg, req: Request, u: dict = Depends(requiere("admin"))):
    dest = [x.strip() for x in body.destinatarios.replace(";", ",").split(",") if x.strip()]
    if any("@" not in x or " " in x for x in dest) or len(dest) > 20:
        raise HTTPException(400, "Revisá los mails (separados por coma, máximo 20)")
    with db.conexion() as con:
        con.execute("INSERT OR REPLACE INTO config VALUES ('alertas_destinatarios', ?)", (", ".join(dest),))
        con.execute("INSERT OR REPLACE INTO config VALUES ('alertas_activo', ?)", ("1" if body.activo else "0",))
    auditar(u["usuario"], ip_de(req), "alertas_config", ", ".join(dest))
    return {"ok": True}


@router.post("/api/alertas/probar")
def probar_alertas(req: Request, u: dict = Depends(requiere("admin"))):
    try:
        dest = enviar_alerta()
    except RuntimeError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(502, f"No se pudo enviar: {str(e)[:200]}")
    auditar(u["usuario"], ip_de(req), "alertas_prueba", ", ".join(dest))
    return {"ok": True, "enviado_a": dest}


def main_alertas():
    """Lo ejecuta el timer de las 08:00."""
    db.init_db()
    with db.conexion() as con:
        activo = _cfg(con, "alertas_activo", "1") == "1"
    if not activo:
        print("Alertas desactivadas"); return
    try:
        dest = enviar_alerta()
        estado, err = _ahora(), ""
        print("Enviado a", dest)
    except Exception as e:
        estado, err = None, f"{_ahora()} {str(e)[:300]}"
        print("Error:", err)
    with db.conexion() as con:
        if estado:
            con.execute("INSERT OR REPLACE INTO config VALUES ('alertas_ultimo_envio', ?)", (estado,))
        con.execute("INSERT OR REPLACE INTO config VALUES ('alertas_ultimo_error', ?)", (err,))


# ------------------------------------------------------------------ informe mensual por mail
class InformeCfg(BaseModel):
    destinatarios: str = ""
    activo: bool = True
    momento: str = "ultimo_dia"


@router.get("/api/informe-mail")
def informe_cfg(u: dict = Depends(requiere("admin"))):
    with db.conexion() as con:
        return {"destinatarios": _cfg(con, "informe_destinatarios"), "activo": _cfg(con, "informe_activo", "1") == "1",
                "momento": _cfg(con, "informe_momento", "ultimo_dia"), "ultimo_envio": _cfg(con, "informe_ultimo_envio"),
                "ultimo_mes": _cfg(con, "informe_ultimo_mes"), "ultimo_error": _cfg(con, "informe_ultimo_error"),
                "smtp_configurado": smtp_listo()}


@router.put("/api/informe-mail")
def guardar_informe_cfg(body: InformeCfg, req: Request, u: dict = Depends(requiere("admin"))):
    dest = [x.strip() for x in body.destinatarios.replace(";", ",").split(",") if x.strip()]
    if any("@" not in x or " " in x for x in dest) or len(dest) > 20:
        raise HTTPException(400, "Revisá los mails (separados por coma, máximo 20)")
    if body.momento not in ("ultimo_dia", "primer_dia"):
        raise HTTPException(400, "Momento inválido")
    with db.conexion() as con:
        con.execute("INSERT OR REPLACE INTO config VALUES ('informe_destinatarios', ?)", (", ".join(dest),))
        con.execute("INSERT OR REPLACE INTO config VALUES ('informe_activo', ?)", ("1" if body.activo else "0",))
        con.execute("INSERT OR REPLACE INTO config VALUES ('informe_momento', ?)", (body.momento,))
    auditar(u["usuario"], ip_de(req), "informe_config", f"{body.momento} {', '.join(dest)}")
    return {"ok": True}


@router.post("/api/informe-mail/probar")
def probar_informe(req: Request, mes: Optional[str] = None, u: dict = Depends(requiere("admin"))):
    from .informe import enviar_informe
    mes = mes or date.today().strftime("%Y-%m")
    try:
        dest = enviar_informe(mes)
    except RuntimeError as e:
        raise HTTPException(400, str(e))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"No se pudo enviar: {str(e)[:200]}")
    auditar(u["usuario"], ip_de(req), "informe_prueba", f"{mes} {', '.join(dest)}")
    return {"ok": True, "enviado_a": dest, "mes": mes}


# ------------------------------------------------------------------ importes en revisión (contracargos)
# v37 (Emanuel, 16/11/2026): un 1507 'accredited' con estado 'pagado' es un reintegro por una disputa ganada
# (reverso), no un valor en revisión: se muestra aparte y no suma al total.
ESTADO_REINTEGRO = "pagado"
NO_REINTEGRO = f"LOWER(IFNULL(estado,'')) <> '{ESTADO_REINTEGRO}'"


@router.get("/api/valores-revision")
@router.get("/api/contracargos")
def contracargos(desde: Optional[str] = None, hasta: Optional[str] = None, por: str = "presentacion",
                 u: dict = Depends(usuario_actual)):
    if not config.MOD_CONTRACARGOS:  # v27: la instancia no usa valores en revisión
        raise HTTPException(404, "No disponible")
    d, h = _rango(desde, hasta, 179)
    campo = "fecha_compra" if por == "compra" else "fecha_pres"
    with db.conexion() as con:
        todas = _rows(con, f"""SELECT c.*, (SELECT id FROM casos k WHERE k.orderIdgral = c.orden_resuelta LIMIT 1) caso_id
                FROM contracargos c WHERE substr(c.{campo},1,10) BETWEEN ? AND ? ORDER BY c.{campo} DESC""", (d, h))
        por_mes = _rows(con, f"""SELECT substr({campo},1,7) mes, COUNT(*) casos, ROUND(SUM(importe),2) importe
                FROM contracargos WHERE substr({campo},1,10) BETWEEN ? AND ? AND {NO_REINTEGRO} GROUP BY 1 ORDER BY 1""", (d, h))
        rango = con.execute("SELECT MIN(fecha_pres), MAX(fecha_pres), MAX(cargado_en) FROM contracargos").fetchone()
    filas = [f for f in todas if (f.get("estado") or "").lower() != ESTADO_REINTEGRO]
    reint = [f for f in todas if (f.get("estado") or "").lower() == ESTADO_REINTEGRO]
    tot = {"casos": len(filas), "importe": round(sum(f["importe"] or 0 for f in filas), 2),
           "con_venta": sum(1 for f in filas if f["orden_resuelta"]), "sin_cruce": sum(1 for f in filas if not f["orden_resuelta"])}
    return {"desde": d, "hasta": h, "por": por, "totales": tot, "por_mes": por_mes, "filas": filas,
            "reintegros": {"filas": reint, "casos": len(reint), "importe": round(sum(f["importe"] or 0 for f in reint), 2)},
            "datos": {"desde": rango[0], "hasta": rango[1], "cargado_en": rango[2]}}


# ---------------------------------------------------------------- v32: tarjetas de prueba
class PruebaIn(BaseModel):
    tarjeta: str
    nota: str = ""


_RE_TARJ = re.compile(r"^\d{6}\*{4}\d{4}$")


@router.get("/api/pruebas")
def pruebas_listar(u: dict = Depends(requiere("admin", "supervisor"))):
    with db.conexion() as con:
        filas = [dict(r) for r in con.execute(
            "SELECT id, tarjeta, nota, creado_por, creado_en FROM operaciones_prueba ORDER BY tarjeta").fetchall()]
    return {"tarjetas": filas}


@router.post("/api/pruebas")
def pruebas_agregar(body: PruebaIn, req: Request, u: dict = Depends(requiere("admin"))):
    t = (body.tarjeta or "").strip().replace(" ", "")
    if not _RE_TARJ.match(t):
        raise HTTPException(400, "La tarjeta va enmascarada como la muestra el conciliador: 6 dígitos, ****, 4 dígitos (ej. 493702****9065)")
    nota = (body.nota or "").strip()[:200]
    with db.conexion() as con:
        if con.execute("SELECT 1 FROM operaciones_prueba WHERE tarjeta = ?", (t,)).fetchone():
            raise HTTPException(409, "Esa tarjeta ya está en la lista")
        con.execute("INSERT INTO operaciones_prueba (tarjeta, nota, creado_por, creado_en) VALUES (?,?,?,?)",
                    (t, nota, u["usuario"], datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
    auditar(u["usuario"], ip_de(req), "prueba_agregar", f"{t} {nota}"[:300])
    return {"ok": True}


@router.delete("/api/pruebas/{pid}")
def pruebas_borrar(pid: int, req: Request, u: dict = Depends(requiere("admin"))):
    with db.conexion() as con:
        r = con.execute("SELECT tarjeta FROM operaciones_prueba WHERE id = ?", (pid,)).fetchone()
        if not r:
            raise HTTPException(404, "No existe")
        con.execute("DELETE FROM operaciones_prueba WHERE id = ?", (pid,))
    auditar(u["usuario"], ip_de(req), "prueba_quitar", r[0])
    return {"ok": True}
