"""v41: Conciliación Commander — venta de Plusmar contra los reportes "Detalle de Liquidación" del Commander.

Módulo separado de la conciliación de tarjetas (Payway): sus propias tablas (comm_*), su API (/api/commander/) y su
pantalla. Flujo:
  1. El administrativo elige el PERÍODO (el mismo que exportó del Commander: un día, dos días...) y sube los reportes.
     El archivo se lee en el navegador (frontend/src/commander.js) y llega acá ordenado, en tandas. Un reporte queda
     cargado solo si sus renglones suman exacto el "Total Liquidación" del pie y todas sus fechas caen en el período.
  2. "Conciliar": busca en nuestra base la venta de ese mismo período (ventas_plusmar_todo, la venta completa que trae
     sp_ventas_plusmar todas las noches) y cruza. El resultado se GUARDA (historial) con fecha, hora y usuario, junto con
     una firma de los reportes y de la venta del período: si después cambia algo, avisa para volver a conciliar.
  3. Resultado: indicadores, justificación por estado, tabla y comentarios por boleto (atados al boleto, no al período).

Regla de cruce (Mariano, 17/11/2026): importeOrig de la base contra "a Caja" del Commander, por empresa, boleto y tipo
(venta, anulación, devolución). Solo renglones de pasaje; la tasa de embarque ("T. Emb.") se informa aparte.
Estados: CONCILIA · ANULADO_CMD (v42, explicado: vendido y anulado o devuelto en el Commander dentro del período, suma
cero y el boleto no tiene movimientos en nuestra base) · DESCUENTO (sin uso desde la v44: la venta se compara por su neto, importeOrig - importeDescuento) · RETENCION (explicado:
anulación o devolución donde el Commander devuelve menos; el importe original coincide) · DIF_IMPORTE · SOLO_COMMANDER ·
SOLO_BASE · DUPLICADO. La suma de (Commander - base) de todos los estados da exacto la diferencia neta.
"""
import csv
import io
import json
import re
from datetime import date, datetime, timedelta
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from . import config, db, security
from .main_deps import auditar, ip_de, requiere

router = APIRouter()

TODOS = ("admin", "supervisor", "consulta", "externo")
OPERAN = ("admin", "supervisor")
COMENTAN = ("admin", "supervisor", "externo")
ESTADO_TEXTO = {"CONCILIA": "Conciliado", "ANULADO_CMD": "Vendido y anulado en el Commander", "DESCUENTO": "Descuento en el Commander", "RETENCION": "Retención en anulación o devolución",
                "DIF_IMPORTE": "Diferencia de importe", "SOLO_COMMANDER": "Solo en el Commander", "SOLO_BASE": "Solo en nuestra base",
                "DUPLICADO": "Duplicado"}
EXPLICADOS = {"DESCUENTO", "RETENCION", "ANULADO_CMD"}
# v43 (Mariano, 18/11/2026): un boleto vendido y anulado en el Commander (suma cero, sin movimientos en nuestra base) NO es
# diferencia: no va a la justificación ni a "Con diferencia" ni al conteo de boletos con diferencia. Se ve aparte.
SIN_DIFERENCIA = {"CONCILIA", "ANULADO_CMD"}
# v42: versión de las reglas de cruce; si cambia, las conciliaciones guardadas avisan que hay que volver a conciliar
REGLAS = "v44"
TIPO_TEXTO = {"venta": "Venta", "anulacion": "Anulación", "devolucion": "Devolución"}
CANAL_TEXTO = {"comun": "Común (VEB)", "web": "Web Plusmar", "app": "App Plusmar"}
MAX_LINEAS_ENVIO = 2500
MAX_LINEAS_REPORTE = 60000
MAX_DIAS_PERIODO = 31
RESULTADOS_GUARDADOS = 5  # por período se guarda el detalle de las últimas 5 conciliaciones (el encabezado, siempre)
COLS_RES = ["empresa", "boleto", "tipo", "canal", "canal_base", "canal_commander", "fecha", "medio", "a_caja", "importe_orig",
            "descuento", "dif", "estado", "n_commander", "n_base", "orden", "localizador"]


def _ahora():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _rows(con, sql, p=()):
    return [dict(r) for r in con.execute(sql, p).fetchall()]


def periodo(desde, hasta):
    try:
        d, h = date.fromisoformat(str(desde)[:10]), date.fromisoformat(str(hasta)[:10])
    except ValueError:
        raise HTTPException(400, "Período inválido")
    if d > h:
        raise HTTPException(400, "El período empieza después de que termina")
    if (h - d).days + 1 > MAX_DIAS_PERIODO:
        raise HTTPException(400, f"El período puede tener hasta {MAX_DIAS_PERIODO} días")
    return d.isoformat(), h.isoformat()


def canal_base(entro_por) -> str:
    e = (entro_por or "").strip().lower()
    if e in config.COMMANDER_ENTRO_APP:
        return "app"
    if "_" in e and e.split("_")[-1] in config.COMMANDER_ENTRO_WEB:
        return "web"
    return "comun"


def _tipo_base(estado) -> Optional[str]:
    e = (estado or "").strip().lower().replace("ó", "o")
    return {"venta": "venta", "devolucion": "devolucion", "anulacion": "anulacion"}.get(e)


_TXT = re.compile(r"[^\w\s\-./:*#°ºÑñáéíóúÁÉÍÓÚ]")


def _t(v, n=40):
    return _TXT.sub("", str(v or "")).strip()[:n]


def _fecha_ok(v):
    v = (v or "").strip()
    return v if re.fullmatch(r"\d{4}-\d{2}-\d{2}( \d{2}:\d{2})?", v) else None


def _ids_transportistas():
    return list(config.COMMANDER_TRANSPORTISTAS.keys())


# ---------------------------------------------------------------- 1. carga de reportes
class ReporteIn(BaseModel):
    desde: str
    hasta: str
    archivo: str
    hoja: str = ""
    empresa: str
    agencia: str
    nro: str = ""
    ref: str = ""
    cierre: str
    lineas_esperadas: int
    total_pie: float
    total_lineas: float
    pasajes: float
    tasas: float
    emisiones_pie: Optional[int] = None
    devoluciones_pie: Optional[int] = None
    desde_lineas: Optional[str] = None
    hasta_lineas: Optional[str] = None


class LineaIn(BaseModel):
    seccion: str
    concepto: str
    forma: str = ""
    medio: str = ""
    boleto: str
    doc: str = ""
    importe: Optional[float] = None
    a_caja: float
    iva: Optional[float] = None
    tipo: str = ""
    tran: str = ""
    total: Optional[float] = None
    ent: str = ""
    numero: str = ""
    fecha: Optional[str] = None
    desc_especial: int = 0
    remitido: int = 0


class LineasIn(BaseModel):
    lineas: List[LineaIn]


@router.post("/api/commander/carga")
def carga_iniciar(body: ReporteIn, u: dict = Depends(requiere(*OPERAN))):
    d, h = periodo(body.desde, body.hasta)
    empresa = body.empresa.strip().upper()
    agencia = body.agencia.strip().upper()
    if empresa not in set(config.COMMANDER_TRANSPORTISTAS.values()):
        raise HTTPException(400, f"La empresa {empresa} del reporte no está configurada (COMMANDER_TRANSPORTISTAS)")
    canal = config.COMMANDER_AGENCIAS.get(agencia)
    if not canal:
        raise HTTPException(400, f"La agencia {agencia} del reporte no está configurada (COMMANDER_AGENCIAS)")
    if not 0 < body.lineas_esperadas <= MAX_LINEAS_REPORTE:
        raise HTTPException(400, "Cantidad de renglones inválida")
    if abs(round(body.total_lineas, 2) - round(body.total_pie, 2)) > 0.05:
        raise HTTPException(400, "La suma de los renglones no da el Total Liquidación del pie: el archivo puede estar incompleto")
    dl, hl = _fecha_ok(body.desde_lineas), _fecha_ok(body.hasta_lineas)
    if (dl and dl[:10] < d) or (hl and hl[:10] > h):
        raise HTTPException(400, f"El reporte {empresa} · {agencia} tiene movimientos del {dl[:10] if dl else '?'} al {hl[:10] if hl else '?'}, "
                                 f"fuera del período elegido ({d} al {h})")
    with db.conexion() as con:
        viejas = [r[0] for r in con.execute("SELECT id FROM comm_reportes WHERE estado='cargando' AND cargado_en < ?",
                                            ((datetime.now() - timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S"),))]
        for rid in viejas:
            con.execute("DELETE FROM comm_lineas WHERE reporte_id=?", (rid,))
            con.execute("DELETE FROM comm_reportes WHERE id=?", (rid,))
        cur = con.execute("""INSERT INTO comm_reportes (desde, hasta, empresa, agencia, canal, nro, ref, fecha_cierre, archivo, hoja,
                lineas_esperadas, total_pie, total_lineas, pasajes, tasas, emisiones_pie, devoluciones_pie, desde_lineas,
                hasta_lineas, estado, cargado_por, cargado_en, origen) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'cargando',?,?,'excel')""",
                          (d, h, empresa, agencia, canal, _t(body.nro, 20), _t(body.ref, 30), _fecha_ok(body.cierre),
                           _t(body.archivo, 120), _t(body.hoja, 60), body.lineas_esperadas, round(body.total_pie, 2),
                           round(body.total_lineas, 2), round(body.pasajes, 2), round(body.tasas, 2), body.emisiones_pie,
                           body.devoluciones_pie, dl, hl, u["usuario"], _ahora()))
        rid = cur.lastrowid
    return {"id": rid, "canal": canal}


def _reporte_cargando(con, rid, u):
    r = con.execute("SELECT * FROM comm_reportes WHERE id=?", (rid,)).fetchone()
    if not r or r["estado"] != "cargando":
        raise HTTPException(404, "Esa carga no existe o ya se cerró")
    if r["cargado_por"] != u["usuario"]:
        raise HTTPException(403, "La carga la empezó otro usuario")
    return r


@router.post("/api/commander/carga/{rid}/lineas")
def carga_lineas(rid: int, body: LineasIn, u: dict = Depends(requiere(*OPERAN))):
    if not body.lineas or len(body.lineas) > MAX_LINEAS_ENVIO:
        raise HTTPException(400, f"Entre 1 y {MAX_LINEAS_ENVIO} renglones por envío")
    datos = []
    for l in body.lineas:
        if l.seccion not in TIPO_TEXTO or l.concepto not in ("pasaje", "tasa") or not re.fullmatch(r"\d{4,20}", l.boleto.strip()):
            raise HTTPException(400, f"Renglón inválido (boleto {_t(l.boleto, 20)})")
        datos.append((rid, l.seccion, l.concepto, _t(l.forma, 10), _t(l.medio, 12), l.boleto.strip(), _t(l.doc, 30),
                      l.importe, round(l.a_caja, 2), l.iva, _t(l.tipo, 4), _t(l.tran, 20), l.total, _t(l.ent, 12),
                      _t(l.numero, 30), _fecha_ok(l.fecha), 1 if l.desc_especial else 0, 1 if l.remitido else 0))
    with db.conexion() as con:
        r = _reporte_cargando(con, rid, u)
        if (r["lineas"] or 0) + len(datos) > r["lineas_esperadas"]:
            raise HTTPException(400, "Llegaron más renglones de los anunciados")
        con.executemany("""INSERT INTO comm_lineas (reporte_id, seccion, concepto, forma, medio, boleto, doc, importe, a_caja, iva,
                tipo, tran, total, ent, numero, fecha, desc_especial, remitido) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", datos)
        con.execute("UPDATE comm_reportes SET lineas = lineas + ? WHERE id=?", (len(datos), rid))
    return {"ok": True}


@router.post("/api/commander/carga/{rid}/cerrar")
def carga_cerrar(rid: int, req: Request, u: dict = Depends(requiere(*OPERAN))):
    with db.conexion() as con:
        r = _reporte_cargando(con, rid, u)
        n, s, fmin, fmax = con.execute("SELECT COUNT(*), ROUND(SUM(a_caja),2), MIN(substr(fecha,1,10)), MAX(substr(fecha,1,10)) "
                                       "FROM comm_lineas WHERE reporte_id=?", (rid,)).fetchone()
        mal = n != r["lineas_esperadas"] or abs((s or 0) - r["total_pie"]) > 0.05
        fuera = (fmin and fmin < r["desde"]) or (fmax and fmax > r["hasta"])
        if mal or fuera:
            con.execute("DELETE FROM comm_lineas WHERE reporte_id=?", (rid,))
            con.execute("DELETE FROM comm_reportes WHERE id=?", (rid,))
            raise HTTPException(400, "La carga llegó incompleta (renglones o total distintos). No se guardó nada: volvé a subirlo." if mal
                                else f"El reporte tiene movimientos del {fmin} al {fmax}, fuera del período. No se guardó nada.")
        previos = [x[0] for x in con.execute("""SELECT id FROM comm_reportes WHERE desde=? AND hasta=? AND empresa=? AND agencia=?
                AND estado='ok'""", (r["desde"], r["hasta"], r["empresa"], r["agencia"]))]
        for p in previos:
            con.execute("DELETE FROM comm_lineas WHERE reporte_id=?", (p,))
            con.execute("DELETE FROM comm_reportes WHERE id=?", (p,))
        con.execute("UPDATE comm_reportes SET estado='ok' WHERE id=?", (rid,))
    auditar(u["usuario"], ip_de(req), "commander_carga",
            f"{r['desde']} al {r['hasta']} {r['empresa']} {r['agencia']} renglones={n} total={s}" + (" (reemplaza)" if previos else ""))
    return {"ok": True, "reemplazo": bool(previos)}


# ---------------------------------------------------------------- 1b. (v45) carga desde la base
# La tabla config.COMMANDER_TABLA_BASE (unibus.sittPlusmar, de Emanuel) trae los mismos renglones que el Excel "Detalle de
# Liquidación": verificado el 20/11/2026 renglón por renglón en 5 reportes de la 2.ª quincena de octubre (6.445 renglones,
# 0 diferencias de boleto, tipo, importe = "a Caja" y tasa). Cada renglón trae pasaje (importe) y tasa (importeTEmb) juntos;
# acá se guardan como dos renglones, igual que el Excel. Convive con la carga de Excel: no reemplaza un reporte subido
# desde Excel salvo que se pida.
SECCION_BASE = {"VENTAS": "venta", "ANULACIONES": "anulacion", "DEVOLUCIONES": "devolucion"}


def _conectar_base():
    import pymysql
    return pymysql.connect(host=config.DB_HOST, port=config.DB_PORT, user=config.DB_USER, password=config.DB_PASS,
                           database=config.DB_NAME, charset="utf8mb4", cursorclass=pymysql.cursors.DictCursor,
                           connect_timeout=20, read_timeout=300)


class TraerIn(BaseModel):
    desde: str
    hasta: str
    reemplazar_excel: bool = False


def _fstr(v):
    if v is None:
        return None
    if isinstance(v, (datetime, date)):
        return v.strftime("%Y-%m-%d %H:%M") if isinstance(v, datetime) else v.strftime("%Y-%m-%d")
    return _fecha_ok(str(v)[:16])


def _num(v):
    return round(float(v or 0), 2)


@router.post("/api/commander/base/traer")
def traer_de_base(body: TraerIn, req: Request, u: dict = Depends(requiere(*OPERAN))):
    d, h = periodo(body.desde, body.hasta)
    tabla = config.COMMANDER_TABLA_BASE
    if not tabla:
        raise HTTPException(400, "La lectura desde la base no está configurada (COMMANDER_TABLA_BASE)")
    h1 = (date.fromisoformat(h) + timedelta(days=1)).isoformat()
    try:
        cn = _conectar_base()
        try:
            cur = cn.cursor()
            cur.execute(f"SELECT DISTINCT nroLiquidacion FROM {tabla} WHERE fechaVenta >= %s AND fechaVenta < %s", (d, h1))
            liqs = sorted({str(r["nroLiquidacion"]).strip() for r in cur.fetchall() if r["nroLiquidacion"] is not None})
            filas = []
            if liqs:
                cur.execute(f"""SELECT pool, agencia, nroLiquidacion, estado, boleto, importe, importeTEmb, medioPago, documento,
                        fechaVenta, importeTotalLiquidacion, fechaCierre FROM {tabla}
                        WHERE nroLiquidacion IN ({','.join(['%s'] * len(liqs))})""", liqs)
                filas = list(cur.fetchall())
        finally:
            cn.close()
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(502, f"No se pudo leer {tabla}: {str(e)[:200]}")
    if not filas:
        return {"desde": d, "hasta": h, "tabla": tabla, "resultados": [],
                "mensaje": f"La base no tiene renglones del Commander con fecha del {d} al {h}."}
    grupos = {}
    for f in filas:
        k = ((f["pool"] or "").strip().upper(), (f["agencia"] or "").strip().upper())
        grupos.setdefault(k, []).append(f)
    empresas = set(config.COMMANDER_TRANSPORTISTAS.values())
    resultados = []
    for (emp, ag), rs in sorted(grupos.items()):
        res = {"empresa": emp, "agencia": ag, "canal": config.COMMANDER_AGENCIAS.get(ag), "renglones": len(rs),
               "liquidaciones": sorted({str(r["nroLiquidacion"]).strip() for r in rs})}
        resultados.append(res)
        if emp not in empresas:
            res["estado"] = "error"; res["detalle"] = f"La empresa {emp} no está configurada (COMMANDER_TRANSPORTISTAS)"; continue
        if not res["canal"]:
            res["estado"] = "error"; res["detalle"] = f"La agencia {ag} no está configurada (COMMANDER_AGENCIAS)"; continue
        fechas = [_fstr(r["fechaVenta"]) for r in rs]
        fmin, fmax = min(x for x in fechas if x), max(x for x in fechas if x)
        if fmin[:10] < d or fmax[:10] > h:
            res["estado"] = "error"
            res["detalle"] = (f"La liquidación {', '.join(res['liquidaciones'])} tiene movimientos del {fmin[:10]} al {fmax[:10]}, "
                              f"fuera del período ({d} al {h}). Elegí el período completo de la liquidación.")
            continue
        malos = sorted({str(r["estado"]) for r in rs if str(r["estado"] or "").strip().upper() not in SECCION_BASE})
        if malos:
            res["estado"] = "error"; res["detalle"] = f"Estados desconocidos en la tabla: {', '.join(malos)}"; continue
        tot_liq = {}
        for r in rs:
            tot_liq.setdefault(str(r["nroLiquidacion"]).strip(), set()).add(_num(r["importeTotalLiquidacion"]))
        if any(len(v) != 1 for v in tot_liq.values()):
            res["estado"] = "error"; res["detalle"] = "La tabla trae más de un Total Liquidación para la misma liquidación"; continue
        total_pie = round(sum(next(iter(v)) for v in tot_liq.values()), 2)
        lineas = []
        for r in rs:
            sec = SECCION_BASE[str(r["estado"]).strip().upper()]
            bol = str(int(r["boleto"])) if r["boleto"] is not None else ""
            if not re.fullmatch(r"\d{4,20}", bol):
                continue
            fch = _fstr(r["fechaVenta"])
            base = (sec, _t(r["medioPago"] or "", 12), bol, _t(r["documento"] or "", 30), fch)
            lineas.append((base[0], "pasaje", base[1], base[2], base[3], _num(r["importe"]), _num(r["importe"]), base[4]))
            if abs(_num(r["importeTEmb"])) >= 0.005:
                lineas.append((base[0], "tasa", base[1], base[2], base[3], _num(r["importeTEmb"]), _num(r["importeTEmb"]), base[4]))
        if len(lineas) > MAX_LINEAS_REPORTE:
            res["estado"] = "error"; res["detalle"] = "Demasiados renglones para un reporte"; continue
        total_lineas = round(sum(l[6] for l in lineas), 2)
        pasajes = round(sum(l[6] for l in lineas if l[1] == "pasaje"), 2)
        tasas = round(sum(l[6] for l in lineas if l[1] == "tasa"), 2)
        res.update(pasajes=pasajes, tasas=tasas, total=total_pie)
        if abs(total_lineas - total_pie) > 0.05:
            res["estado"] = "error"
            res["detalle"] = f"La suma de los renglones ({total_lineas:,.2f}) no da el Total Liquidación ({total_pie:,.2f}): la tabla puede estar incompleta"
            continue
        cierre = max((_fstr(r["fechaCierre"]) or "" for r in rs), default="") or None
        with db.conexion() as con:
            prev = con.execute("""SELECT id, IFNULL(origen,'excel') origen FROM comm_reportes WHERE desde=? AND hasta=? AND empresa=?
                    AND agencia=? AND estado='ok'""", (d, h, emp, ag)).fetchall()
            if any(p["origen"] != "base" for p in prev) and not body.reemplazar_excel:
                res["estado"] = "omitido"; res["detalle"] = "Ya estaba cargado desde Excel: se dejó el del Excel"; continue
            cur2 = con.execute("""INSERT INTO comm_reportes (desde, hasta, empresa, agencia, canal, nro, ref, fecha_cierre, archivo, hoja,
                    lineas_esperadas, total_pie, total_lineas, pasajes, tasas, emisiones_pie, devoluciones_pie, desde_lineas,
                    hasta_lineas, estado, cargado_por, cargado_en, origen, lineas)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'ok',?,?,'base',?)""",
                               (d, h, emp, ag, res["canal"], _t(",".join(res["liquidaciones"]), 20), "", cierre, _t(f"base: {tabla}", 120), "",
                                len(lineas), total_pie, total_lineas, pasajes, tasas,
                                sum(1 for l in lineas if l[0] == "venta" and l[1] == "pasaje"),
                                sum(1 for l in lineas if l[0] != "venta" and l[1] == "pasaje"), fmin, fmax, u["usuario"], _ahora(), len(lineas)))
            rid = cur2.lastrowid
            con.executemany("""INSERT INTO comm_lineas (reporte_id, seccion, concepto, forma, medio, boleto, doc, importe, a_caja, iva,
                    tipo, tran, total, ent, numero, fecha, desc_especial, remitido) VALUES (?,?,?,?,?,?,?,?,?,NULL,'','',NULL,'','',?,0,0)""",
                            [(rid, l[0], l[1], "", l[2], l[3], l[4], l[5], l[6], l[7]) for l in lineas])
            for p in prev:
                con.execute("DELETE FROM comm_lineas WHERE reporte_id=?", (p["id"],))
                con.execute("DELETE FROM comm_reportes WHERE id=?", (p["id"],))
        res["estado"] = "cargado"; res["reemplazo"] = bool(prev)
        res["detalle"] = "Cargado desde la base" + (" (reemplaza al anterior)" if prev else "")
    cargados = [r for r in resultados if r["estado"] == "cargado"]
    auditar(u["usuario"], ip_de(req), "commander_traer_base",
            f"{d} al {h} {tabla}: " + ", ".join(f"{r['empresa']} {r['agencia']} {r['estado']}" for r in resultados))
    return {"desde": d, "hasta": h, "tabla": tabla, "resultados": resultados, "cargados": len(cargados)}


@router.delete("/api/commander/reportes/{rid}")
def reporte_borrar(rid: int, req: Request, u: dict = Depends(requiere(*OPERAN))):
    with db.conexion() as con:
        r = con.execute("SELECT * FROM comm_reportes WHERE id=?", (rid,)).fetchone()
        if not r:
            raise HTTPException(404, "No existe")
        con.execute("DELETE FROM comm_lineas WHERE reporte_id=?", (rid,))
        con.execute("DELETE FROM comm_reportes WHERE id=?", (rid,))
    auditar(u["usuario"], ip_de(req), "commander_borrado", f"{r['desde']} al {r['hasta']} {r['empresa']} {r['agencia']}")
    return {"ok": True}


# ---------------------------------------------------------------- firmas (para avisar que algo cambió)
def _reportes(con, d, h):
    return _rows(con, """SELECT id, empresa, agencia, canal, nro, ref, fecha_cierre, archivo, hoja, lineas, total_pie, pasajes, tasas,
            emisiones_pie, devoluciones_pie, desde_lineas, hasta_lineas, cargado_por, cargado_en, IFNULL(origen,'excel') origen
            FROM comm_reportes WHERE desde=? AND hasta=? AND estado='ok' ORDER BY canal, empresa""", (d, h))


def _firma_reportes(reps):
    return REGLAS + "|" + "|".join(f"{r['id']}:{r['lineas']}:{r['total_pie']}" for r in sorted(reps, key=lambda x: x["id"]))


def _firma_base(con, d, h):
    ids = _ids_transportistas()
    if not ids:
        return "sin transportistas"
    n, s, dsc = con.execute(f"""SELECT COUNT(*), ROUND(SUM(IFNULL(importeOrig,0)),2), ROUND(SUM(IFNULL(importeDescuento,0)),2)
            FROM main.ventas_plusmar_todo WHERE fecha_base BETWEEN ? AND ? AND idTransportista IN ({','.join('?' * len(ids))})""",
                            [d, h, *ids]).fetchone()
    return f"{n}:{s or 0}:{dsc or 0}"


def _base_hasta(con):
    r = con.execute("SELECT MAX(fecha_base) FROM main.ventas_plusmar_todo").fetchone()
    return r[0] if r else None


# ---------------------------------------------------------------- 2. conciliar
def _cruzar(con, d, h, reps):
    cargados = {(r["empresa"], r["canal"]) for r in reps}
    ids_rep = [r["id"] for r in reps]
    emp_de = config.COMMANDER_TRANSPORTISTAS
    canal_rep = {r["id"]: (r["empresa"], r["canal"]) for r in reps}
    cmd, tasa_cmd = {}, 0.0
    if ids_rep:
        for l in con.execute(f"""SELECT reporte_id, seccion, concepto, boleto, importe, a_caja, fecha, medio, forma
                FROM comm_lineas WHERE reporte_id IN ({','.join('?' * len(ids_rep))})""", ids_rep):
            emp, canal = canal_rep[l["reporte_id"]]
            if l["concepto"] == "tasa":
                tasa_cmd += l["a_caja"] or 0
                continue
            k = (emp, l["boleto"], l["seccion"])
            g = cmd.setdefault(k, {"n": 0, "a_caja": 0.0, "importe": 0.0, "canal": canal, "fecha": l["fecha"], "medio": l["medio"] or l["forma"]})
            g["n"] += 1
            g["a_caja"] += l["a_caja"] or 0
            g["importe"] += abs(l["importe"] or 0)
    base, tasa_base = {}, 0.0
    if emp_de and cargados:
        ph = ",".join("?" * len(emp_de))
        for v in con.execute(f"""SELECT idTransportista, boleto, estadoTicket, importeOrig, importeDescuento, importeImpuestos,
                fechaVenta, entroPor, orderIdgral, localizador FROM main.ventas_plusmar_todo
                WHERE fecha_base BETWEEN ? AND ? AND idTransportista IN ({ph})""", [d, h, *emp_de.keys()]):
            emp = emp_de.get(int(v["idTransportista"]))
            tipo = _tipo_base(v["estadoTicket"])
            canal = canal_base(v["entroPor"])
            if not emp or not tipo or not v["boleto"] or (emp, canal) not in cargados:
                continue
            tasa_base += v["importeImpuestos"] or 0
            k = (emp, str(v["boleto"]).strip(), tipo)
            g = base.setdefault(k, {"n": 0, "orig": 0.0, "desc": 0.0, "canal": canal, "fecha": v["fechaVenta"],
                                    "orden": v["orderIdgral"], "localizador": v["localizador"]})
            g["n"] += 1
            g["orig"] += v["importeOrig"] or 0
            g["desc"] += v["importeDescuento"] or 0
    filas = []
    for k in set(cmd) | set(base):
        c, b = cmd.get(k), base.get(k)
        vc = round(c["a_caja"], 2) if c else 0.0
        # v44 (Mariano, 18/11/2026): en las ventas la base se compara por su importe NETO (importeOrig - importeDescuento),
        # que es lo que informa el Commander. Antes se comparaba importeOrig y la venta con descuento quedaba como
        # diferencia "explicada" (DESCUENTO). Anulaciones y devoluciones siguen contra importeOrig.
        if b and k[2] == "venta":
            vb = round(b["orig"] - b["desc"], 2)
        else:
            vb = round(b["orig"], 2) if b else 0.0
        dif = round(vc - vb, 2)
        if (c and c["n"] > 1) or (b and b["n"] > 1):
            est = "DUPLICADO"
        elif c and not b:
            est = "SOLO_COMMANDER"
        elif b and not c:
            est = "SOLO_BASE"
        elif abs(dif) < 0.005:
            est = "CONCILIA"
        elif k[2] != "venta" and abs(round(c["importe"], 2) - abs(vb)) < 0.005:
            est = "RETENCION"
        else:
            est = "DIF_IMPORTE"
        filas.append({"empresa": k[0], "boleto": k[1], "tipo": k[2], "canal": (c or b)["canal"],
                      "canal_base": b["canal"] if b else None, "canal_commander": c["canal"] if c else None,
                      "fecha": (c and c["fecha"]) or (b and (b["fecha"] or "")[:16]) or None, "medio": c["medio"] if c else None,
                      "a_caja": vc if c else None, "importe_orig": vb if b else None, "descuento": round(b["desc"], 2) if b else None,
                      "dif": dif, "estado": est, "n_commander": c["n"] if c else 0, "n_base": b["n"] if b else 0,
                      "orden": b["orden"] if b else None, "localizador": b["localizador"] if b else None})
    # v42: boletos vendidos y anulados (o devueltos) en el Commander dentro del período, que suman cero y no tienen ningún
    # movimiento en nuestra base (ej. venta y anulación en la agencia U06): no son diferencias.
    por_boleto = {}
    for f in filas:
        por_boleto.setdefault((f["empresa"], f["boleto"]), []).append(f)
    for grupo in por_boleto.values():
        if len(grupo) >= 2 and all(f["estado"] == "SOLO_COMMANDER" for f in grupo) and abs(sum(f["a_caja"] or 0 for f in grupo)) < 0.005:
            for f in grupo:
                f["estado"] = "ANULADO_CMD"
    return filas, round(tasa_cmd, 2), round(tasa_base, 2)


def _estadisticas(filas):
    """v44: resumen por empresa (pool) y canal de una conciliación."""
    g = {}
    for f in filas:
        e = g.setdefault((f["empresa"], f["canal"]), {"movimientos": 0, "bol": set(), "conciliados": 0, "anulados": 0, "con_diferencia": 0,
                                                     "commander": 0.0, "base": 0.0, "explicado": 0.0})
        e["movimientos"] += 1
        e["bol"].add(f["boleto"])
        e["conciliados"] += f["estado"] == "CONCILIA"
        e["anulados"] += f["estado"] == "ANULADO_CMD"
        e["con_diferencia"] += f["estado"] not in SIN_DIFERENCIA
        e["commander"] += f["a_caja"] or 0
        e["base"] += f["importe_orig"] or 0
        if f["estado"] in EXPLICADOS:
            e["explicado"] += f["dif"] or 0
    out = []
    for (emp, can), e in sorted(g.items(), key=lambda x: (x[0][0] or "", x[0][1] or "")):
        neta = round(e["commander"] - e["base"], 2)
        out.append({"empresa": emp, "canal": can, "movimientos": e["movimientos"], "boletos": len(e["bol"]), "conciliados": e["conciliados"],
                    "anulados": e["anulados"], "con_diferencia": e["con_diferencia"], "commander": round(e["commander"], 2),
                    "base": round(e["base"], 2), "diferencia_neta": neta, "explicado": round(e["explicado"], 2),
                    "a_analizar": round(neta - e["explicado"], 2)})
    return out


def _guardar_estadisticas(con, cid, filas):
    c = con.execute("SELECT desde, hasta, fecha, usuario, nombre, firma_reportes FROM comm_conciliaciones WHERE id=?", (cid,)).fetchone()
    if not c:
        return
    reglas = (c["firma_reportes"] or "").split("|")[0][:5]
    con.execute("DELETE FROM comm_estadisticas WHERE conc_id=?", (cid,))
    con.executemany("""INSERT INTO comm_estadisticas (conc_id, desde, hasta, fecha, usuario, nombre, reglas, empresa, canal, movimientos,
            boletos, conciliados, anulados, con_diferencia, commander, base, diferencia_neta, explicado, a_analizar)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    [(cid, c["desde"], c["hasta"], c["fecha"], c["usuario"], c["nombre"], reglas, s["empresa"], s["canal"], s["movimientos"],
                      s["boletos"], s["conciliados"], s["anulados"], s["con_diferencia"], s["commander"], s["base"], s["diferencia_neta"],
                      s["explicado"], s["a_analizar"]) for s in _estadisticas(filas)])


def mantenimiento(con=None):
    """v44: (1) completa las estadísticas de conciliaciones que todavía no las tienen (si su detalle existe);
    (2) borra el detalle y el encabezado de las conciliaciones de más de COMMANDER_RETENCION_DIAS, salvo la última de cada
    período; (3) borra los reportes (y sus renglones) de los períodos cuya última actividad es más vieja que ese plazo.
    Las estadísticas y los comentarios de los boletos no se borran. Devuelve lo que hizo."""
    propia = con is None
    if propia:
        ctx = db.conexion()
        con = ctx.__enter__()
    try:
        hecho = {"estadisticas": 0, "conciliaciones": 0, "reportes": 0}
        for (cid,) in con.execute("""SELECT c.id FROM comm_conciliaciones c WHERE NOT EXISTS (SELECT 1 FROM comm_estadisticas e WHERE e.conc_id = c.id)
                AND EXISTS (SELECT 1 FROM comm_resultados r WHERE r.conc_id = c.id)""").fetchall():
            filas = _rows(con, f"SELECT {', '.join(COLS_RES)} FROM comm_resultados WHERE conc_id=?", (cid,))
            _guardar_estadisticas(con, cid, filas)
            hecho["estadisticas"] += 1
        limite = (datetime.now() - timedelta(days=config.COMMANDER_RETENCION_DIAS)).strftime("%Y-%m-%d %H:%M:%S")
        viejas = [r[0] for r in con.execute("""SELECT c.id FROM comm_conciliaciones c WHERE c.fecha < ?
                AND c.id <> (SELECT MAX(x.id) FROM comm_conciliaciones x WHERE x.desde = c.desde AND x.hasta = c.hasta)""", (limite,))]
        for v in viejas:
            con.execute("DELETE FROM comm_resultados WHERE conc_id=?", (v,))
            con.execute("DELETE FROM comm_conciliaciones WHERE id=?", (v,))
        hecho["conciliaciones"] = len(viejas)
        reps = [r[0] for r in con.execute("""SELECT r.id FROM comm_reportes r WHERE IFNULL(r.cargado_en,'') < ?
                AND IFNULL((SELECT MAX(c.fecha) FROM comm_conciliaciones c WHERE c.desde = r.desde AND c.hasta = r.hasta), '') < ?""",
                                         (limite, limite))]
        for rid in reps:
            con.execute("DELETE FROM comm_lineas WHERE reporte_id=?", (rid,))
            con.execute("DELETE FROM comm_reportes WHERE id=?", (rid,))
        hecho["reportes"] = len(reps)
        return hecho
    finally:
        if propia:
            ctx.__exit__(None, None, None)


def _anulados(filas):
    """v43: boletos vendidos y anulados en el Commander (no son diferencia): (boletos distintos, movimientos)."""
    a = [f for f in filas if f["estado"] == "ANULADO_CMD"]
    return len({(f["empresa"], f["boleto"]) for f in a}), len(a)


def _justificacion(filas):
    just, bol = {}, {}
    for f in filas:
        if f["estado"] in SIN_DIFERENCIA or abs(f["dif"]) < 0.005:
            continue
        j = just.setdefault(f["estado"], {"estado": f["estado"], "concepto": ESTADO_TEXTO[f["estado"]], "importe": 0.0,
                                          "boletos": 0, "movimientos": 0, "explicado": f["estado"] in EXPLICADOS})
        j["importe"] += f["dif"]
        j["movimientos"] += 1
        bol.setdefault(f["estado"], set()).add((f["empresa"], f["boleto"]))
    for e, j in just.items():
        j["boletos"] = len(bol.get(e, ()))   # v43: boletos distintos (antes contaba movimientos)
    out = [dict(j, importe=round(j["importe"], 2)) for j in just.values()]
    out.sort(key=lambda j: (j["explicado"], -abs(j["importe"])))
    return out


class PeriodoIn(BaseModel):
    desde: str
    hasta: str


@router.post("/api/commander/conciliar")
def conciliar(body: PeriodoIn, req: Request, u: dict = Depends(requiere(*OPERAN))):
    d, h = periodo(body.desde, body.hasta)
    with db.conexion() as con:
        reps = _reportes(con, d, h)
        if not reps:
            raise HTTPException(400, "No hay reportes del Commander cargados para ese período")
        filas, tc_tasa, tb_tasa = _cruzar(con, d, h, reps)
        tc = round(sum(f["a_caja"] or 0 for f in filas), 2)
        tb = round(sum(f["importe_orig"] or 0 for f in filas), 2)
        just = _justificacion(filas)
        concil = sum(1 for f in filas if f["estado"] == "CONCILIA")
        sin_dif = sum(1 for f in filas if f["estado"] in SIN_DIFERENCIA)
        cur = con.execute("""INSERT INTO comm_conciliaciones (desde, hasta, fecha, usuario, nombre, firma_reportes, firma_base, reportes,
                commander, base, diferencia_neta, explicado, boletos, conciliados, con_diferencia, tasa_commander, tasa_base, base_hasta)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                          (d, h, _ahora(), u["usuario"], u.get("nombre") or u["usuario"], _firma_reportes(reps), _firma_base(con, d, h),
                           len(reps), tc, tb, round(tc - tb, 2), round(sum(j["importe"] for j in just if j["explicado"]), 2),
                           len(filas), concil, len(filas) - sin_dif, tc_tasa, tb_tasa, _base_hasta(con)))
        cid = cur.lastrowid
        con.executemany(f"INSERT INTO comm_resultados (conc_id, {', '.join(COLS_RES)}) VALUES (?{', ?' * len(COLS_RES)})",
                        [(cid, *[f[c] for c in COLS_RES]) for f in filas])
        # del mismo período se guarda el detalle de las últimas conciliaciones; el encabezado (historial) queda siempre
        viejas = [r[0] for r in con.execute("SELECT id FROM comm_conciliaciones WHERE desde=? AND hasta=? ORDER BY id DESC LIMIT -1 OFFSET ?",
                                            (d, h, RESULTADOS_GUARDADOS))]
        for v in viejas:
            con.execute("DELETE FROM comm_resultados WHERE conc_id=?", (v,))
        _guardar_estadisticas(con, cid, filas)   # v44
        mant = mantenimiento(con)                # v44: retención
    auditar(u["usuario"], ip_de(req), "commander_conciliar", f"{d} al {h} reportes={len(reps)} boletos={len(filas)} neta={round(tc - tb, 2)}")
    return {"ok": True, "id": cid}


# ---------------------------------------------------------------- estado del período e historial
def _conc_dict(r):
    return {k: r[k] for k in r.keys() if k not in ("firma_reportes", "firma_base")} if r else None


@router.get("/api/commander/periodo")
def estado_periodo(desde: str, hasta: str, u: dict = Depends(requiere(*TODOS))):
    d, h = periodo(desde, hasta)
    with db.conexion() as con:
        reps = _reportes(con, d, h)
        ult = con.execute("SELECT * FROM comm_conciliaciones WHERE desde=? AND hasta=? ORDER BY id DESC LIMIT 1", (d, h)).fetchone()
        cambios = []
        reportes_eliminados = bool(ult) and not reps
        if ult and not reportes_eliminados:
            if not (ult["firma_reportes"] or "").startswith(REGLAS + "|"):
                cambios.append("Se actualizaron las reglas de conciliación (la venta con descuento se compara contra el importe neto)")
            elif ult["firma_reportes"] != _firma_reportes(reps):
                cambios.append("Se cargaron, reemplazaron o borraron reportes del Commander")
            if ult["firma_base"] != _firma_base(con, d, h):
                cambios.append("La venta del período en nuestra base se actualizó")
        con_detalle = bool(ult) and con.execute("SELECT 1 FROM comm_resultados WHERE conc_id=? LIMIT 1", (ult["id"],)).fetchone() is not None
        base_hasta = _base_hasta(con)
        base_n = _firma_base(con, d, h).split(":")[0]
    esperados = [{"empresa": e, "canal": c, "cargado": next((r for r in reps if r["empresa"] == e and r["canal"] == c), None)}
                 for e, c in config.COMMANDER_ESPERADOS]
    extras = [r for r in reps if (r["empresa"], r["canal"]) not in set(config.COMMANDER_ESPERADOS)]
    return {"desde": d, "hasta": h, "reportes": reps, "esperados": esperados, "otros_reportes": extras,
            "ultima": _conc_dict(ult), "ultima_con_detalle": con_detalle, "cambios": cambios,
            "reportes_eliminados": reportes_eliminados, "retencion_dias": config.COMMANDER_RETENCION_DIAS,
            "base_hasta": base_hasta, "base_boletos_periodo": int(base_n) if base_n.isdigit() else 0,
            "base_incompleta": bool(base_hasta and base_hasta < h)}


@router.get("/api/commander/historial")
def historial(u: dict = Depends(requiere(*TODOS))):
    with db.conexion() as con:
        rows = _rows(con, """SELECT c.*, EXISTS(SELECT 1 FROM comm_resultados r WHERE r.conc_id = c.id) con_detalle,
                (c.id = (SELECT MAX(x.id) FROM comm_conciliaciones x WHERE x.desde = c.desde AND x.hasta = c.hasta)) es_ultima
                FROM comm_conciliaciones c ORDER BY c.id DESC LIMIT 60""")
    for r in rows:
        r.pop("firma_reportes", None)
        r.pop("firma_base", None)
    return {"historial": rows, "retencion_dias": config.COMMANDER_RETENCION_DIAS}


@router.delete("/api/commander/conciliaciones/{cid}")
def conciliacion_borrar(cid: int, req: Request, u: dict = Depends(requiere("admin"))):
    """v44: el Admin borra una conciliación del historial (detalle, encabezado y su resumen). La última de cada período no
    se puede borrar (es el resultado vigente). Los comentarios de los boletos no se tocan."""
    with db.conexion() as con:
        c = con.execute("SELECT id, desde, hasta, fecha FROM comm_conciliaciones WHERE id=?", (cid,)).fetchone()
        if not c:
            raise HTTPException(404, "Esa conciliación no existe")
        ult = con.execute("SELECT MAX(id) FROM comm_conciliaciones WHERE desde=? AND hasta=?", (c["desde"], c["hasta"])).fetchone()[0]
        if ult == cid:
            raise HTTPException(400, "Es la conciliación vigente del período: no se puede borrar")
        con.execute("DELETE FROM comm_resultados WHERE conc_id=?", (cid,))
        con.execute("DELETE FROM comm_estadisticas WHERE conc_id=?", (cid,))
        con.execute("DELETE FROM comm_conciliaciones WHERE id=?", (cid,))
    auditar(u["usuario"], ip_de(req), "commander_borrar_conciliacion", f"#{cid} {c['desde']} al {c['hasta']} del {c['fecha']}")
    return {"ok": True}


@router.get("/api/commander/estadisticas")
def estadisticas(u: dict = Depends(requiere("admin", "supervisor", "consulta"))):
    """v44: trazabilidad. Cada conciliación (cuándo y quién), días entre conciliaciones, y por pool (empresa) el % de
    movimientos con diferencia y el importe a analizar de la conciliación vigente de cada período."""
    with db.conexion() as con:
        mantenimiento(con)
        concs = _rows(con, """SELECT conc_id id, MIN(desde) desde, MAX(hasta) hasta, MIN(fecha) fecha, MIN(nombre) nombre, MIN(usuario) usuario,
                MIN(reglas) reglas, SUM(movimientos) movimientos, SUM(con_diferencia) con_diferencia, ROUND(SUM(a_analizar),2) a_analizar
                FROM comm_estadisticas GROUP BY conc_id ORDER BY MIN(fecha)""")
        vig = _rows(con, """SELECT e.* FROM comm_estadisticas e WHERE e.conc_id = (SELECT MAX(x.conc_id) FROM comm_estadisticas x
                WHERE x.desde = e.desde AND x.hasta = e.hasta)""")
    prev = None
    for c in concs:
        try:
            dt = datetime.strptime(c["fecha"][:19], "%Y-%m-%d %H:%M:%S")
            c["dias_desde_anterior"] = round((dt - prev).total_seconds() / 86400, 1) if prev else None
            prev = dt
        except (TypeError, ValueError):
            c["dias_desde_anterior"] = None
    pools = {}
    for e in vig:
        p = pools.setdefault(e["empresa"], {"empresa": e["empresa"], "movimientos": 0, "anulados": 0, "con_diferencia": 0, "commander": 0.0,
                                            "a_analizar": 0.0, "explicado": 0.0, "periodos": set()})
        for k in ("movimientos", "anulados", "con_diferencia"):
            p[k] += e[k] or 0
        for k in ("commander", "a_analizar", "explicado"):
            p[k] += e[k] or 0
        p["periodos"].add((e["desde"], e["hasta"]))
    por_pool = []
    for p in pools.values():
        base_mov = max(1, p["movimientos"] - p["anulados"])
        por_pool.append({"empresa": p["empresa"], "movimientos": p["movimientos"], "con_diferencia": p["con_diferencia"],
                         "pct_diferencia": round(100 * p["con_diferencia"] / base_mov, 2), "a_analizar": round(p["a_analizar"], 2),
                         "explicado": round(p["explicado"], 2), "commander": round(p["commander"], 2), "periodos": len(p["periodos"])})
    por_pool.sort(key=lambda x: -x["pct_diferencia"])
    serie = {}
    for e in vig:
        s = serie.setdefault(e["empresa"], {})
        s[e["hasta"]] = round(s.get(e["hasta"], 0) + (e["a_analizar"] or 0), 2)
    dias = [c["dias_desde_anterior"] for c in concs if c["dias_desde_anterior"] is not None]
    return {"conciliaciones": concs[::-1][:60], "total_conciliaciones": len(concs),
            "promedio_dias_entre": round(sum(dias) / len(dias), 1) if dias else None,
            "por_pool": por_pool, "serie": [{"empresa": k, "puntos": [{"x": x, "y": y} for x, y in sorted(v.items())]} for k, v in sorted(serie.items())],
            "retencion_dias": config.COMMANDER_RETENCION_DIAS}


# ---------------------------------------------------------------- 3. resultado guardado
def _hilos(con, claves=None):
    hil = {}
    for r in con.execute("""SELECT h.id, h.empresa, h.boleto, h.tipo, h.estado, h.resuelto_por, COUNT(c.id) n
            FROM comm_hilos h LEFT JOIN comm_comentarios c ON c.hilo_id = h.id GROUP BY h.id"""):
        hil[(r["empresa"], r["boleto"], r["tipo"])] = dict(r)
    return hil


def _valido(v, opciones):
    if v in (None, ""):
        return None
    if v not in opciones:
        raise HTTPException(400, "Filtro inválido")
    return v


def _filtrar(filas, hil, empresa=None, canal=None, tipo=None, estado=None, q=None, comentarios=None):
    out = []
    qq = (q or "").strip()[:40]
    for f in filas:
        if empresa and f["empresa"] != empresa:
            continue
        if canal and f["canal"] != canal:
            continue
        if tipo and f["tipo"] != tipo:
            continue
        if estado == "DIFERENCIAS":
            if f["estado"] in SIN_DIFERENCIA:
                continue
        elif estado and f["estado"] != estado:
            continue
        hh = hil.get((f["empresa"], f["boleto"], f["tipo"]))
        if comentarios == "con" and not (hh and hh["n"]):
            continue
        if comentarios == "abiertos" and not (hh and hh["n"] and hh["estado"] == "abierto"):
            continue
        if qq and qq not in f["boleto"] and qq.upper() not in (f["orden"] or "").upper() and qq.upper() not in (f["localizador"] or "").upper():
            continue
        out.append(f)
    return out


def _cargar_resultado(con, cid):
    c = con.execute("SELECT * FROM comm_conciliaciones WHERE id=?", (cid,)).fetchone()
    if not c:
        raise HTTPException(404, "Esa conciliación no existe")
    filas = _rows(con, f"SELECT {', '.join(COLS_RES)} FROM comm_resultados WHERE conc_id=?", (cid,))
    if not filas and c["boletos"]:
        raise HTTPException(410, "El detalle de esa conciliación ya no se guarda (se conservan las 5 últimas de cada período). Volvé a conciliar el período.")
    for f in filas:
        f["explicado"] = f["estado"] in EXPLICADOS
    return c, filas


def _filtros(empresa, canal, tipo, estado, comentarios):
    return (_valido(empresa, set(config.COMMANDER_TRANSPORTISTAS.values())), _valido(canal, set(CANAL_TEXTO)),
            _valido(tipo, set(TIPO_TEXTO)), _valido(estado, set(ESTADO_TEXTO) | {"DIFERENCIAS"}), _valido(comentarios, {"con", "abiertos"}))


@router.get("/api/commander/resultado")
def resultado(id: int, empresa: Optional[str] = None, canal: Optional[str] = None, tipo: Optional[str] = None,
              estado: Optional[str] = None, q: Optional[str] = None, comentarios: Optional[str] = None, pagina: int = 1,
              por_pagina: int = 50, u: dict = Depends(requiere(*TODOS))):
    empresa, canal, tipo, estado, comentarios = _filtros(empresa, canal, tipo, estado, comentarios)
    por_pagina = max(10, min(por_pagina, 200))
    pagina = max(1, pagina)
    with db.conexion() as con:
        c, filas = _cargar_resultado(con, id)
        hil = _hilos(con)
    # indicadores y justificación con los filtros de empresa, canal y tipo (no con el de estado, que es la tarjeta)
    alcance = _filtrar(filas, hil, empresa, canal, tipo)
    tc = round(sum(f["a_caja"] or 0 for f in alcance), 2)
    tb = round(sum(f["importe_orig"] or 0 for f in alcance), 2)
    just = _justificacion(alcance)
    concil = sum(1 for f in alcance if f["estado"] == "CONCILIA")
    an_bol, an_mov = _anulados(alcance)
    lista = _filtrar(alcance, hil, None, None, None, estado, q, comentarios)
    lista.sort(key=lambda f: (f["estado"] in SIN_DIFERENCIA, -abs(f["dif"]), f["empresa"], f["boleto"]))
    pag = lista[(pagina - 1) * por_pagina: pagina * por_pagina]
    for f in pag:
        hh = hil.get((f["empresa"], f["boleto"], f["tipo"]))
        f["comentarios"] = hh["n"] if hh else 0
        f["hilo_estado"] = hh["estado"] if hh and hh["n"] else None
        f["resuelto_por"] = hh["resuelto_por"] if hh else None
    abiertos = sum(1 for f in alcance if (hh := hil.get((f["empresa"], f["boleto"], f["tipo"]))) and hh["n"] and hh["estado"] == "abierto")
    return {"conciliacion": _conc_dict(c),
            "totales": {"commander": tc, "base": tb, "diferencia_neta": round(tc - tb, 2), "boletos": len(alcance),
                        "conciliados": concil, "con_diferencia": len(alcance) - concil - an_mov, "justificacion": just,
                        "anulados_boletos": an_bol, "anulados_movimientos": an_mov,
                        "justificacion_suma": round(sum(j["importe"] for j in just), 2),
                        "explicado": round(sum(j["importe"] for j in just if j["explicado"]), 2),
                        "tasa_commander": c["tasa_commander"], "tasa_base": c["tasa_base"], "hilos_abiertos": abiertos},
            "detalle": {"total": len(lista), "pagina": pagina, "por_pagina": por_pagina, "filas": pag,
                        "suma_dif": round(sum(f["dif"] for f in lista), 2),
                        "suma_commander": round(sum(f["a_caja"] or 0 for f in lista), 2),
                        "suma_base": round(sum(f["importe_orig"] or 0 for f in lista), 2)}}


def _clave(empresa, boleto, tipo):
    empresa = (empresa or "").strip().upper()
    boleto = (boleto or "").strip()
    if empresa not in set(config.COMMANDER_TRANSPORTISTAS.values()) or not re.fullmatch(r"\d{4,20}", boleto) or tipo not in TIPO_TEXTO:
        raise HTTPException(400, "Boleto inválido")
    return empresa, boleto, tipo


@router.get("/api/commander/boleto")
def boleto(id: int, empresa: str, boleto: str, tipo: str, u: dict = Depends(requiere(*TODOS))):
    """Detalle de un boleto en la conciliación id: renglones del Commander y venta de la base del período."""
    empresa, boleto, tipo = _clave(empresa, boleto, tipo)
    with db.conexion() as con:
        c = con.execute("SELECT desde, hasta FROM comm_conciliaciones WHERE id=?", (id,)).fetchone()
        if not c:
            raise HTTPException(404, "Esa conciliación no existe")
        d, h = c["desde"], c["hasta"]
        cmd = _rows(con, """SELECT r.agencia, r.canal, l.seccion, l.concepto, l.forma, l.medio, l.doc, l.importe, l.a_caja, l.iva,
                l.tran, l.total, l.ent, l.numero, l.fecha FROM comm_lineas l JOIN comm_reportes r ON r.id = l.reporte_id
                WHERE r.desde=? AND r.hasta=? AND r.estado='ok' AND r.empresa=? AND l.boleto=? AND l.seccion=? ORDER BY l.concepto, l.id""",
                    (d, h, empresa, boleto, tipo))
        ids = [k for k, v in config.COMMANDER_TRANSPORTISTAS.items() if v == empresa]
        base = []
        if ids:
            base = [v for v in _rows(con, f"""SELECT fechaVenta, estadoTicket, orderIdgral, localizador, importeOrig, importeDescuento,
                    importeImpuestos, importeCobrado, entroPor, denOrigen, denDestino, formaPago, detallePago
                    FROM main.ventas_plusmar_todo WHERE boleto=? AND idTransportista IN ({','.join('?' * len(ids))})
                    AND fecha_base BETWEEN ? AND ?""", [boleto, *ids, d, h]) if _tipo_base(v["estadoTicket"]) == tipo]
        for v in base:
            v["canal"] = canal_base(v.pop("entroPor"))
        hilo = con.execute("SELECT * FROM comm_hilos WHERE empresa=? AND boleto=? AND tipo=?", (empresa, boleto, tipo)).fetchone()
        coms = _rows(con, "SELECT fecha, usuario, nombre, rol, texto FROM comm_comentarios WHERE hilo_id=? ORDER BY id",
                     (hilo["id"],)) if hilo else []
    return {"commander": cmd, "base": base, "hilo": dict(hilo) if hilo else None, "comentarios": coms}


# ---------------------------------------------------------------- comentarios por boleto
class ComentarioIn(BaseModel):
    empresa: str
    boleto: str
    tipo: str
    texto: str


def _hilo(con, empresa, boleto, tipo, usuario):
    r = con.execute("SELECT * FROM comm_hilos WHERE empresa=? AND boleto=? AND tipo=?", (empresa, boleto, tipo)).fetchone()
    if r:
        return r
    con.execute("""INSERT INTO comm_hilos (empresa, boleto, tipo, estado, creado_en, creado_por, actualizado_en)
                   VALUES (?,?,?,'abierto',?,?,?)""", (empresa, boleto, tipo, _ahora(), usuario, _ahora()))
    return con.execute("SELECT * FROM comm_hilos WHERE empresa=? AND boleto=? AND tipo=?", (empresa, boleto, tipo)).fetchone()


_LIMITE = {}


@router.post("/api/commander/comentarios")
def comentar(body: ComentarioIn, req: Request, u: dict = Depends(requiere(*COMENTAN))):
    empresa, boleto, tipo = _clave(body.empresa, body.boleto, body.tipo)
    texto = (body.texto or "").strip()
    if not texto or len(texto) > 2000:
        raise HTTPException(400, "El comentario tiene que tener entre 1 y 2.000 caracteres")
    ahora = datetime.now()
    lista = [t for t in _LIMITE.get(u["usuario"], []) if (ahora - t).total_seconds() < 3600]
    if len(lista) >= 60:
        raise HTTPException(429, "Demasiados comentarios en la última hora")
    _LIMITE[u["usuario"]] = lista + [ahora]
    with db.conexion() as con:
        h = _hilo(con, empresa, boleto, tipo, u["usuario"])
        con.execute("INSERT INTO comm_comentarios (hilo_id, fecha, usuario, nombre, rol, texto) VALUES (?,?,?,?,?,?)",
                    (h["id"], _ahora(), u["usuario"], u.get("nombre") or u["usuario"], u["rol"], texto))
        con.execute("UPDATE comm_hilos SET estado='abierto', resuelto_por=NULL, actualizado_en=? WHERE id=?", (_ahora(), h["id"]))
    auditar(u["usuario"], ip_de(req), "commander_comentario", f"{empresa} {boleto} {tipo}")
    return {"ok": True}


class HiloIn(BaseModel):
    empresa: str
    boleto: str
    tipo: str
    estado: str
    resuelto_por: str = ""


@router.patch("/api/commander/hilos")
def hilo_estado(body: HiloIn, req: Request, u: dict = Depends(requiere(*OPERAN))):
    empresa, boleto, tipo = _clave(body.empresa, body.boleto, body.tipo)
    if body.estado not in ("abierto", "resuelto"):
        raise HTTPException(400, "Estado inválido")
    rpor = body.resuelto_por.strip()
    if body.estado == "resuelto" and rpor not in config.COMMANDER_RESUELTO_POR:
        raise HTTPException(400, "Indicá quién lo resolvió")
    with db.conexion() as con:
        h = _hilo(con, empresa, boleto, tipo, u["usuario"])
        con.execute("UPDATE comm_hilos SET estado=?, resuelto_por=?, actualizado_en=? WHERE id=?",
                    (body.estado, rpor if body.estado == "resuelto" else None, _ahora(), h["id"]))
    auditar(u["usuario"], ip_de(req), "commander_hilo", f"{empresa} {boleto} {tipo} {body.estado} {rpor}")
    return {"ok": True}


# ---------------------------------------------------------------- exportar
@router.get("/api/commander/exportar.csv")
def exportar(id: int, req: Request, empresa: Optional[str] = None, canal: Optional[str] = None, tipo: Optional[str] = None,
             estado: Optional[str] = None, q: Optional[str] = None, comentarios: Optional[str] = None,
             u: dict = Depends(requiere(*OPERAN))):
    empresa, canal, tipo, estado, comentarios = _filtros(empresa, canal, tipo, estado, comentarios)
    with db.conexion() as con:
        c, filas = _cargar_resultado(con, id)
        hil = _hilos(con)
    lista = _filtrar(filas, hil, empresa, canal, tipo, estado, q, comentarios)
    lista.sort(key=lambda f: (f["estado"] == "CONCILIA", -abs(f["dif"]), f["empresa"], f["boleto"]))
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["Período", "Conciliado el", "Empresa", "Canal", "Tipo", "Boleto", "Fecha", "Medio", "a Caja (Commander)",
                "Base neto (importeOrig - descuento en ventas)", "Descuento (base)", "Commander - base", "Estado", "Explicado", "Orden", "Localizador",
                "Comentarios", "Hilo", "Resuelto por"])
    per = f"{c['desde']} al {c['hasta']}"
    for f in lista:
        hh = hil.get((f["empresa"], f["boleto"], f["tipo"]))
        w.writerow([security.celda_csv(x) for x in [per, c["fecha"], f["empresa"], CANAL_TEXTO.get(f["canal"], f["canal"]), TIPO_TEXTO[f["tipo"]],
                    f["boleto"], f["fecha"], f["medio"], f["a_caja"], f["importe_orig"], f["descuento"], f["dif"],
                    ESTADO_TEXTO[f["estado"]], "Sí" if f["explicado"] else "No", f["orden"], f["localizador"],
                    hh["n"] if hh else 0, hh["estado"] if hh and hh["n"] else "", hh["resuelto_por"] if hh else ""]])
    w.writerow([])
    w.writerow(["Total", "", "", "", "", "", "", "", round(sum(f["a_caja"] or 0 for f in lista), 2),
                round(sum(f["importe_orig"] or 0 for f in lista), 2), "", round(sum(f["dif"] for f in lista), 2)])
    auditar(u["usuario"], ip_de(req), "commander_exportar", f"conciliacion={id} filas={len(lista)}")
    data = "\ufeff" + buf.getvalue()
    return StreamingResponse(iter([data]), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="commander_{c["desde"]}_{c["hasta"]}.csv"'})
