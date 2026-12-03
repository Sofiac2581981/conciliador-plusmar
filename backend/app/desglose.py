"""v28/v29 - Desglose impositivo de las liquidaciones de Payway.

Reproduce el "Desglose de descuentos" y la "Base Imponible IVA" del Resumen Mensual de Liquidaciones de Payway, por mes
de pago y número de establecimiento, con la imputación contable que definió el contador (conceptos de Bejerman,
comprobante de Compras o de Finanzas y centro de costo).
Fuentes (tablas propias, las carga la sincronización):
  - liquidaciones_payway      <- sp_liquidaciones_payway (una fila por liquidación, totales de Pagos_Payway)
  - liquidaciones_payway_det  <- sp_liquidaciones_payway_detalle (v29: arancel por tasa y costo financiero por
                                 código de IVA, desde Liquidadas_Payway)
El total de cada concepto sale siempre de Pagos_Payway; el detalle solo lo abre. Si a una liquidación le falta
detalle (hueco de carga de Payway), la diferencia se muestra aparte y marcada para revisar: nunca se pierde un peso.
Validado contra los resúmenes mensuales de PLUSMAR (oct 2026) y VoyenBus (sep y oct 2026).
"""
import csv
import io
import re
from collections import defaultdict
from datetime import date, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse

from . import config, db, security
from .main_deps import auditar, ip_de, requiere

router = APIRouter()
ROLES = ("admin", "supervisor")
GASTO, CREDITO = "gasto", "credito"
COMPRAS, FINANZAS = "Compras", "Finanzas"
JURISDICCIONES = {"C": "CABA"}  # prov_ingbru de Payway: solo las verificadas contra un resumen
# v33: caja de Finanzas de cada jurisdicción de IIBB, definida por el contador (Rodrigo, 12/11/2026)
CAJAS_IIBB = {"C": "Caja 29 IIBB CABA"}
EPS = 0.005


def _n(v):
    return float(v or 0)


def _fmt_tasa(t):
    return f"{t:.2f}".replace(".", ",")


# ------------------------------------------------------------------ definición de cada renglón
def meta(clave):
    """Texto, grupo, código de Bejerman, comprobante, alícuota de IVA de la base, orden y si hay que revisarlo."""
    cc = config.CENTRO_COSTO
    if clave.startswith("aran:"):
        _, t, plan = (clave.split(":") + ["", ""])[:3]
        if t == "sin_detalle":
            return dict(concepto="Arancel sin detalle por operación", grupo=GASTO, codigo="C00048",
                        cuenta="ARANCEL TARJETA DE CREDITO", comprobante=COMPRAS, cc=cc, alicuota="21", orden=(10, 99, ""),
                        revisar=True, nota="Payway informó el arancel de la liquidación pero no sus operaciones")
        if t == "total":
            return dict(concepto="Arancel (crédito, débito y cuotas)", grupo=GASTO, codigo="C00048",
                        cuenta="ARANCEL TARJETA DE CREDITO", comprobante=COMPRAS, cc=cc, alicuota="21", orden=(10, 0, ""),
                        revisar=False, nota="")
        tasa = float(t)
        if t in config.TASAS_DEBITO:
            tipo, o = "débito", 2
        elif t in config.TASAS_CREDITO:
            tipo, o = ("crédito en cuotas", 1) if plan == "cuotas" else ("crédito 1 pago", 0)
        else:
            tipo, o = None, 3
        concepto = f"Arancel {tipo} {_fmt_tasa(tasa)} %" if tipo else f"Arancel {_fmt_tasa(tasa)} % (tasa no informada)"
        if tipo is None and plan == "cuotas":
            concepto += " en cuotas"
        return dict(concepto=concepto, grupo=GASTO, codigo="C00048", cuenta="ARANCEL TARJETA DE CREDITO", comprobante=COMPRAS,
                    cc=cc, alicuota="21", orden=(10, o, f"{tasa:07.2f}{plan}"), revisar=tipo is None,
                    nota="" if tipo else "La tasa no está entre las acordadas cargadas en la configuración")
    if clave.startswith("cf:"):
        cod = clave[3:]
        tabla = {
            "I": ("Costo financiero gravado 21 %", "C00051", "COSTO FINANCIERO 21%", "21", 0),
            "-": ("Costo financiero gravado 10,5 %", "C00049", "COSTO FINANCIERO TC GRAVADO 10.5%", "10.5", 1),
            "E": ("Costo financiero exento", "C00050", "COSTO FINANCIERO TC NO GRAVADO", "exenta", 2),
            "total": ("Servicio costos financieros (plan cuotas)", "", "Costo financiero", None, 3),
            "sin_detalle": ("Costo financiero sin detalle por operación", "", "a confirmar", None, 4),
        }
        if cod in tabla:
            c, codigo, cuenta, ali, o = tabla[cod]
            return dict(concepto=c, grupo=GASTO, codigo=codigo, cuenta=cuenta, comprobante=COMPRAS, cc=cc, alicuota=ali,
                        orden=(20, o, ""), revisar=cod in ("total", "sin_detalle"),
                        nota="" if cod in ("I", "-", "E") else "Sin detalle por alícuota de IVA")
        return dict(concepto=f"Costo financiero (código de IVA {cod})", grupo=GASTO, codigo="", cuenta="a confirmar",
                    comprobante=COMPRAS, cc=cc, alicuota=None, orden=(20, 5, cod), revisar=True,
                    nota="Código de IVA del costo financiero no verificado")
    if clave.startswith("ret_iibb_1:"):
        _, jur, ali = clave.split(":")
        nombre = JURISDICCIONES.get(jur, f"jurisdicción {jur}" if jur else "jurisdicción sin informar")
        pct = f" {_fmt_tasa(float(ali))} %" if float(ali) else ""
        return dict(concepto=f"Retención IIBB {nombre}{pct}", grupo=CREDITO, codigo="", cuenta=CAJAS_IIBB.get(jur, f"Caja IIBB {nombre}"),
                    comprobante=FINANZAS, cc="", alicuota=None, orden=(60, 1, jur), revisar=jur not in JURISDICCIONES, nota="")
    fijos = {
        "ecommerce": ("Servicio e-commerce", GASTO, "C00048", "ARANCEL TARJETA DE CREDITO", COMPRAS, cc, "21", (30, 0)),
        "otros_cargos": ("Otros cargos de Payway", GASTO, "", "a confirmar", COMPRAS, cc, "21", (30, 1)),
        "otros_descuentos": ("Campaña y otros descuentos sin concepto identificado", GASTO, "C00050", "COSTO FINANCIERO TC NO GRAVADO",
                             COMPRAS, config.CENTRO_COSTO_CAMPANA or cc, "no gravado", (40, 0)),
        # v46: liquidación de puro ajuste (sin ventas y sin ningún concepto conocido): es el descuento por ventas de campaña
        "campania": ("Descuento de campaña (ajuste de Payway)", GASTO, "C00050", "COSTO FINANCIERO TC NO GRAVADO",
                     COMPRAS, config.CENTRO_COSTO_CAMPANA or cc, "no gravado", (40, 1)),
        "iva21": ("IVA crédito fiscal 21 %", CREDITO, "", "IVA crédito fiscal", COMPRAS, "", None, (50, 0)),
        "iva105": ("IVA crédito fiscal 10,5 % (calculado)", CREDITO, "", "IVA crédito fiscal", COMPRAS, "", None, (50, 1)),
        "percep_iva": ("Percepción IVA (RG 2408)", CREDITO, "I00010", "PERCEPCION IVA", COMPRAS, "", None, (55, 0)),
        "ret_iva": ("Retención de IVA", CREDITO, "", "Caja retención IVA (a confirmar)", FINANZAS, "", None, (56, 0)),
        "ret_ganancias": ("Retención de Ganancias", CREDITO, "", "Caja retención Ganancias (a confirmar)", FINANZAS, "", None, (56, 1)),
        "ret_iibb_sirtac": ("Retención IIBB SIRTAC", CREDITO, "", "Caja 74 IIBB SIRTAC", FINANZAS, "", None, (60, 0)),
        "ret_iibb_2": ("Retención IIBB (régimen 2)", CREDITO, "", "Caja IIBB (a confirmar)", FINANZAS, "", None, (60, 2)),
        "ret_iibb_3": ("Retención IIBB (régimen 3)", CREDITO, "", "Caja IIBB (a confirmar)", FINANZAS, "", None, (60, 3)),
        "ret_iibb_5": ("Retención IIBB (otros regímenes)", CREDITO, "", "Caja IIBB (a confirmar)", FINANZAS, "", None, (60, 4)),
        "percep_iibb_bsas": ("Percepción IIBB Buenos Aires", CREDITO, "", "Percepción IIBB Buenos Aires (a confirmar)", COMPRAS, "", None, (62, 0)),
        "percep_iibb_agip": ("Percepción IIBB CABA (AGIP)", CREDITO, "", "Percepción IIBB CABA (a confirmar)", COMPRAS, "", None, (62, 1)),
        "ret_iibb_agip": ("Retención IIBB CABA (AGIP)", CREDITO, "", CAJAS_IIBB["C"], FINANZAS, "", None, (60, 5)),
        "imp_ley_25413": ("Impuesto Ley 25.413 (débitos y créditos)", CREDITO, "I00003", "IMPUESTO DEBITOS Y CREDITOS", COMPRAS, "", None, (65, 0)),
        "ret_sellos": ("Retención impuesto de sellos", CREDITO, "", "a confirmar", FINANZAS, "", None, (66, 0)),
    }
    c, g, codigo, cuenta, comp, ccc, ali, o = fijos[clave]
    # v34: el residuo (lo que Payway descuenta sin una columna conocida) siempre se revisa contra el resumen: puede ser
    # la campaña o un concepto nuevo de Payway que todavía no está mapeado
    revisar = "a confirmar" in cuenta or clave == "otros_descuentos"
    nota = ""
    if clave == "iva105":
        nota = "IVA 10,5 % = base × 10,5 % redondeado por liquidación; Payway no lo informa por separado (±centavos)"
    elif clave == "campania":
        nota = ("Liquidación de ajuste de Payway sin ventas: todo su importe es el descuento por ventas de campaña "
                "(en el resumen de Payway figura como \"Dto. por Ventas de Campaña\")")
    elif clave == "otros_descuentos":
        nota = ("Payway descontó un importe sin concepto identificado (campañas u otro concepto nuevo): "
                "pasar la liquidación contra el resumen de Payway")
    return dict(concepto=c, grupo=g, codigo=codigo, cuenta=cuenta, comprobante=comp, cc=ccc, alicuota=ali,
                orden=o + ("",), revisar=revisar, nota=nota)


SIMPLES = [  # (clave, columnas de liquidaciones_payway que suma)
    ("ecommerce", ("cargo_ecommerce",)), ("otros_cargos", ("cargo_pex", "imp_serv", "cargo_x_liq")),
    ("otros_descuentos", ("otros_descuentos",)), ("percep_iva", ("ret_iva_especial",)), ("ret_iva", ("ret_iva",)),
    ("ret_ganancias", ("ret_ganancias",)), ("ret_iibb_sirtac", ("ret_iibb_sirtac",)), ("ret_iibb_2", ("ret_iibb_2",)),
    ("ret_iibb_3", ("ret_iibb_3",)), ("ret_iibb_5", ("ret_iibb_5", "ret_iibb_6")), ("percep_iibb_bsas", ("percep_iibb_bsas",)),
    ("percep_iibb_agip", ("percep_iibb_agip",)), ("ret_iibb_agip", ("ret_iibb_agip",)), ("imp_ley_25413", ("imp_ley_25413",)),
    ("ret_sellos", ("ret_sellos",)),
]
IVA_COLS = ("iva_arancel", "iva_costo_financiero", "iva_cargo_ecommerce", "iva1_xlj", "iva2_xlj", "iva_cargo_x_liq")


def _clave_liq(r):
    return (r.get("nro_comercio"), r.get("nro_liq"), r.get("fecha_presentacion"), r.get("fecha_pago"))


def valores_liquidacion(r, det):
    """Importe de cada renglón para una liquidación (r: fila de liquidaciones_payway; det: sus filas de detalle)."""
    out = defaultdict(float)
    arancel, cf, bruto = _n(r.get("arancel")), _n(r.get("costo_financiero")), _n(r.get("bruto"))
    usar_detalle = det is not None
    # arancel: total de Pagos_Payway, abierto por tasa y plan con el detalle
    if not usar_detalle:
        out["aran:total"] += arancel
    else:
        suma = 0.0
        for d in det:
            a = _n(d.get("arancel"))
            if abs(a) >= EPS:
                out[f"aran:{_n(d.get('tasa_arancel')):.2f}:{d.get('plan') or '1 pago'}"] += a
                suma += a
        resto = round(arancel - suma, 2)
        if abs(resto) >= EPS:
            implicita = f"{abs(resto / bruto) * 100:.2f}" if (not det and abs(bruto) >= EPS) else None
            if implicita and implicita in (config.TASAS_DEBITO | config.TASAS_CREDITO):
                out[f"aran:{implicita}:1 pago"] += resto  # liquidación sin detalle: tasa implícita acordada
                out["_sin_detalle_aran"] += resto
            else:
                out["aran:sin_detalle"] += resto
    # costo financiero: total de Pagos_Payway, abierto por código de IVA con el detalle
    if not usar_detalle:
        if abs(cf) >= EPS:
            out["cf:total"] += cf
    else:
        suma = 0.0
        for d in det:
            c = _n(d.get("costo_financiero"))
            if abs(c) >= EPS:
                out[f"cf:{d.get('codigo_iva_cf') or '-'}"] += c
                suma += c
        resto = round(cf - suma, 2)
        if abs(resto) >= EPS:
            out["cf:sin_detalle"] += resto
    for clave, cols in SIMPLES:
        out[clave] += sum(_n(r.get(c)) for c in cols)
    v = _n(r.get("ret_iibb_1"))
    if abs(v) >= EPS:
        jur = (r.get("jurisdiccion_iibb_1") or "").strip().upper()
        out[f"ret_iibb_1:{jur}:{_n(r.get('alicuota_iibb_1')):.2f}"] += v
    # IVA: total exacto de Pagos_Payway; 10,5 % calculado sobre la base 10,5 % de la liquidación, 21 % = resto
    iva = sum(_n(r.get(c)) for c in IVA_COLS)
    iva105 = round(out.get("cf:-", 0.0) * 0.105, 2)
    out["iva105"] += iva105
    out["iva21"] += round(iva - iva105, 2)
    res = {k: round(v, 2) for k, v in out.items() if abs(v) >= EPS}
    # v46 (verificado contra el resumen de Visa de octubre 2026: las 4 liquidaciones de este tipo suman los 54.000 de
    # campañas): una liquidación SIN VENTAS cuyo importe entero queda sin concepto es el ajuste de Payway por ventas de
    # campaña. Pagos_Payway no lo identifica (dto_campania siempre 0, tipoliq siempre E) y no tiene operaciones en
    # Liquidadas_Payway. Un residuo dentro de una liquidación con ventas sigue siendo "sin concepto" y se sigue avisando.
    if abs(bruto) < EPS and set(res) == {"otros_descuentos"}:
        res = {"campania": res["otros_descuentos"]}
    return res


def _armar(filas, det_por_liq, hay_detalle):
    tot = defaultdict(float)
    sin_det = 0
    for r in filas:
        det = det_por_liq.get(_clave_liq(r), []) if hay_detalle else None
        vals = valores_liquidacion(r, det)
        if hay_detalle and not det_por_liq.get(_clave_liq(r)) and (abs(_n(r.get("arancel"))) >= EPS or abs(_n(r.get("costo_financiero"))) >= EPS):
            sin_det += 1
        for k, v in vals.items():
            tot[k] += v
    marcado = tot.pop("_sin_detalle_aran", 0.0)
    lineas = []
    for k, v in tot.items():
        if abs(v) < EPS:
            continue
        m = meta(k)
        lineas.append({"clave": k, "importe": round(v, 2), **{x: m[x] for x in ("concepto", "grupo", "codigo", "cuenta", "comprobante",
                                                                             "cc", "alicuota", "revisar", "nota")}, "_orden": m["orden"]})
    lineas.sort(key=lambda x: (0 if x["grupo"] == GASTO else 1, x["_orden"]))
    for x in lineas:
        x.pop("_orden")
    presentado = round(sum(_n(r.get("bruto")) for r in filas), 2)
    neto = round(sum(_n(r.get("neto")) for r in filas), 2)
    descuentos = round(presentado - neto, 2)
    gastos = round(sum(x["importe"] for x in lineas if x["grupo"] == GASTO), 2)
    credito = round(sum(x["importe"] for x in lineas if x["grupo"] == CREDITO), 2)
    bases = defaultdict(float)
    for x in lineas:
        if x["grupo"] == GASTO:
            bases[x["alicuota"] or "sin_clasificar"] += x["importe"]
    base = [{"alicuota": a, "importe": round(bases[a], 2)} for a in ("21", "10.5", "exenta", "no gravado", "sin_clasificar")
            if abs(bases.get(a, 0)) >= EPS]
    pct = (lambda v: round(v / presentado * 100, 4) if presentado else 0.0)
    suma = round(gastos + credito, 2)
    return {
        "liquidaciones": len(filas), "liquidaciones_sin_detalle": sin_det, "arancel_tasa_implicita": round(marcado, 2),
        "presentado": presentado, "descuentos": descuentos, "neto": neto, "gastos": gastos, "credito_fiscal": credito,
        "pct_descuentos": pct(descuentos), "pct_gastos": pct(gastos), "pct_credito_fiscal": pct(credito),
        "suma_renglones": suma, "diferencia_control": round(descuentos - suma, 2), "cierra": abs(descuentos - suma) < EPS,
        "base_imponible": base, "base_control": round(sum(b["importe"] for b in base) - gastos, 2),
        "base_exenta_informada": round(sum(_n(r.get("base_exenta_iva")) for r in filas), 2),
        "lineas": lineas,
    }


# ------------------------------------------------------------------ lectura
def _mes(mes: Optional[str]):
    if mes is None:
        mes = (date.today().replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    if not re.fullmatch(r"20[0-9]{2}-(0[1-9]|1[0-2])", mes or ""):
        raise HTTPException(400, "Mes inválido (formato AAAA-MM)")
    d = date.fromisoformat(mes + "-01")
    h = (d.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    return mes, d.isoformat(), h.isoformat()


def _datos(d, h):
    with db.conexion() as con:
        filas = [dict(r) for r in con.execute(
            "SELECT * FROM liquidaciones_payway WHERE fecha_pago BETWEEN ? AND ? ORDER BY nro_comercio, fecha_pago, nro_liq",
            (d, h)).fetchall()]
        det = [dict(r) for r in con.execute(
            "SELECT * FROM liquidaciones_payway_det WHERE fecha_pago BETWEEN ? AND ?", (d, h)).fetchall()]
        hay = con.execute("SELECT COUNT(*) FROM main.liquidaciones_payway_det").fetchone()[0] > 0
    por = defaultdict(list)
    for x in det:
        por[_clave_liq(x)].append(x)
    return filas, por, hay


def _etiqueta(nro):
    partes = [config.COMERCIO_ETIQUETAS.get(str(nro), "").upper(), str(nro), config.COMERCIO_BANCOS.get(str(nro), "")]
    return " · ".join(p for p in partes if p)


def _bloques(filas, det, hay):
    por = defaultdict(list)
    for r in filas:
        por[r["nro_comercio"]].append(r)
    return [{"comercio": k, "etiqueta": _etiqueta(k), "banco": config.COMERCIO_BANCOS.get(str(k), ""), **_armar(v, det, hay)}
            for k, v in sorted(por.items())]


@router.get("/api/desglose/meses")
def meses(u: dict = Depends(requiere(*ROLES))):
    with db.conexion() as con:
        filas = con.execute("""SELECT substr(fecha_pago,1,7) mes, COUNT(*) liquidaciones, MAX(actualizado_en) actualizado
                               FROM liquidaciones_payway WHERE fecha_pago IS NOT NULL GROUP BY 1 ORDER BY 1 DESC""").fetchall()
    return {"meses": [dict(r) for r in filas], "sugerido": _mes(None)[0]}


@router.get("/api/desglose")
def desglose(mes: Optional[str] = None, u: dict = Depends(requiere(*ROLES))):
    mes, d, h = _mes(mes)
    filas, det, hay = _datos(d, h)
    return {"mes": mes, "desde": d, "hasta": h, "comercios": _bloques(filas, det, hay), "total": _armar(filas, det, hay),
            "con_detalle": hay, "centro_costo": config.CENTRO_COSTO,
            "actualizado": max((r.get("actualizado_en") or "" for r in filas), default=None)}


@router.get("/api/desglose/liquidaciones")
def liquidaciones(mes: Optional[str] = None, u: dict = Depends(requiere(*ROLES))):
    mes, d, h = _mes(mes)
    filas, det, hay = _datos(d, h)
    out = []
    for r in filas:
        dl = det.get(_clave_liq(r), []) if hay else None
        vals = valores_liquidacion(r, dl)
        vals.pop("_sin_detalle_aran", None)
        out.append({"comercio": r["nro_comercio"], "nro_liq": r["nro_liq"], "fecha_presentacion": r["fecha_presentacion"],
                    "fecha_pago": r["fecha_pago"], "bruto": round(_n(r["bruto"]), 2), "neto": round(_n(r["neto"]), 2),
                    "descuentos": round(_n(r["bruto"]) - _n(r["neto"]), 2), "sin_detalle": bool(hay and not dl and (
                        abs(_n(r.get("arancel"))) >= EPS or abs(_n(r.get("costo_financiero"))) >= EPS)), "valores": vals})
    return {"mes": mes, "filas": out}


@router.get("/api/desglose.csv")
def exportar(req: Request, mes: Optional[str] = None, u: dict = Depends(requiere(*ROLES))):
    mes, d, h = _mes(mes)
    filas, det, hay = _datos(d, h)
    bloques = [(b["etiqueta"], b) for b in _bloques(filas, det, hay)] + [("Total", _armar(filas, det, hay))]
    buf = io.StringIO()
    wr = csv.writer(buf, delimiter=";")
    c = security.celda_csv
    wr.writerow([f"Desglose impositivo de liquidaciones Payway - {config.EMPRESA_NOMBRE} - pagos de {mes}"])
    for nombre, b in bloques:
        wr.writerow([])
        wr.writerow([f"Comercio: {nombre}", "", "", "", "", f"{b['liquidaciones']} liquidaciones"])
        wr.writerow(["Concepto", "Código Bejerman", "Cuenta / caja", "Comprobante", "Centro de costo", "Importe", "% s/presentado"])
        wr.writerow(["Total presentado", "", "", "", "", c(b["presentado"]), ""])
        for x in b["lineas"]:
            wr.writerow([x["concepto"] + (" (revisar)" if x["revisar"] else ""), x["codigo"], x["cuenta"], x["comprobante"], x["cc"],
                         c(x["importe"]), c(round(x["importe"] / b["presentado"] * 100, 4) if b["presentado"] else 0.0)])
        wr.writerow(["Total gastos", "", "", "", "", c(b["gastos"]), c(b["pct_gastos"])])
        wr.writerow(["Total crédito fiscal", "", "", "", "", c(b["credito_fiscal"]), c(b["pct_credito_fiscal"])])
        wr.writerow(["Total descuentos", "", "", "", "", c(b["descuentos"]), c(b["pct_descuentos"])])
        wr.writerow(["Saldo (neto percibido)", "", "", "", "", c(b["neto"]), ""])
        wr.writerow(["Base imponible IVA"])
        for x in b["base_imponible"]:
            wr.writerow([f"  Base {x['alicuota']}", "", "", "", "", c(x["importe"]), ""])
        wr.writerow(["Control: descuentos - suma de renglones", "", "", "", "", c(b["diferencia_control"]), ""])
        wr.writerow(["Control: base imponible - gastos", "", "", "", "", c(b["base_control"]), ""])
    claves = [(x["clave"], x["concepto"]) for x in bloques[-1][1]["lineas"]]
    wr.writerow([])
    wr.writerow(["Detalle por liquidación"])
    wr.writerow(["Comercio", "Liquidación", "Fecha presentación", "Fecha pago", "Presentado"] + [t for _, t in claves]
                + ["Total descuentos", "Neto", "Sin detalle por operación"])
    for r in filas:
        dl = det.get(_clave_liq(r), []) if hay else None
        v = valores_liquidacion(r, dl)
        wr.writerow([r["nro_comercio"], r["nro_liq"], r["fecha_presentacion"], r["fecha_pago"], c(round(_n(r["bruto"]), 2))]
                    + [c(v.get(k, 0.0)) for k, _ in claves]
                    + [c(round(_n(r["bruto"]) - _n(r["neto"]), 2)), c(round(_n(r["neto"]), 2)), "sí" if (hay and not dl) else ""])
    auditar(u["usuario"], ip_de(req), "exportar_desglose", f"{mes} liquidaciones={len(filas)}")
    data = "\ufeff" + buf.getvalue()
    return StreamingResponse(iter([data]), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="desglose_impositivo_{mes}.csv"'})


# ---------------------------------------------------------------- v34: ítems nuevos (para la alerta diaria)
def items_nuevos(dias=7):
    """Liquidaciones con fecha de pago en los últimos `dias` días que traen algo que el conciliador no reconoce:
    importe sin concepto identificado, tasa de arancel no acordada, código de IVA o jurisdicción de IIBB nuevos, o
    liquidaciones sin detalle por operación. Hay que pasarlas contra el resumen de Payway."""
    h = date.today()
    d = (h - timedelta(days=dias)).isoformat()
    filas, det, hay = _datos(d, h.isoformat())
    out = []
    for r in filas:
        dl = det.get(_clave_liq(r), []) if hay else None
        vals = valores_liquidacion(r, dl)
        motivos = []
        if vals.pop("_sin_detalle_aran", None):
            motivos.append(("Sin detalle por operación (arancel ubicado por su tasa implícita)", None))
        for k, v in vals.items():
            # solo lo que el conciliador no reconoce (no los renglones conocidos que esperan definición contable)
            nuevo = k == "otros_descuentos" or (k.startswith(("aran:", "cf:", "ret_iibb_1:")) and not k.endswith(":total")
                                                and meta(k)["revisar"])
            if nuevo:
                motivos.append((meta(k)["concepto"], v))
        if hay and not dl and (abs(_n(r.get("arancel"))) >= EPS or abs(_n(r.get("costo_financiero"))) >= EPS) \
                and not any(t.startswith("Sin detalle") for t, _ in motivos):
            motivos.append(("Sin detalle por operación", None))
        for texto, v in motivos:
            out.append({"comercio": r.get("nro_comercio"), "etiqueta": _etiqueta(r.get("nro_comercio")),
                        "nro_liq": r.get("nro_liq"), "fecha_pago": r.get("fecha_pago"), "concepto": texto,
                        "importe": round(v, 2) if v is not None else None})
    out.sort(key=lambda x: (x["fecha_pago"] or "", x["comercio"] or "", x["nro_liq"] or ""), reverse=True)
    return out
