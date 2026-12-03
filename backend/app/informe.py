"""Informe mensual por mail.
  python -m app.informe            -> lo ejecuta el timer (08:35 y 21:05): manda solo si corresponde según la configuración
  python -m app.informe --mes 2026-10 --forzar   -> manda ese mes ahora
"""
import argparse
import calendar
from datetime import date, datetime, timedelta

from . import config, db
from .extras import _cfg, _p, enviar_correo, smtp_listo

ADMIN = {"usuario": "informe", "nombre": "Informe mensual", "rol": "admin"}
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"]
ESTADOS = {"CONCILIA": "Conciliado", "SOLO_VENTA": "Solo en ventas", "SOLO_PAYWAY": "Solo en Payway", "DIF_IMPORTE": "Diferencia de importe",
           "DIF_FECHA": "Diferencia de fecha", "DUPLICADO": "Duplicado", "autoconciliado_Venta": "Autoconciliado (ventas)",
           "autoconciliado_Payway": "Autoconciliado (Payway)"}


def _pct(v):
    return "—" if v is None else f"{v:.2f} %".replace(".", ",")


def _n(v):
    return f"{int(v or 0):,}".replace(",", ".")


def armar_informe(mes: str):
    """El informe mensual va al cliente: siempre con su alcance (v23) y con todos los comercios (v27), aunque lo envíe a mano un Admin."""
    with db.vista_plusmar():
        return _armar_informe(mes)


def _armar_informe(mes: str):
    from . import extras, main, ventas
    y, m = int(mes[:4]), int(mes[5:7])
    d = date(y, m, 1).isoformat()
    h = date(y, m, calendar.monthrange(y, m)[1]).isoformat()
    k = main.kpis(desde=d, hasta=h, estado=None, estado_pago=None, tipo=None, u=ADMIN)
    l = main.liquidaciones(desde=d, hasta=h, u=ADMIN)
    c = extras.costos_medio_pago(desde=d, hasta=h, u=ADMIN)
    a = extras.auditoria_aranceles(desde=d, hasta=h, u=ADMIN)
    # v27: sin venta completa (MOD_VENTAS=0) el informe arranca directo por la conciliación
    r = (ventas.resto(desde=d, hasta=h, alcance="todo", medio=None, estado=None, q=None, pagina=1, por_pagina=10, canal=None, u=ADMIN)
         if config.MOD_VENTAS else None)
    t, lt = k["totales"], l["totales"]
    rt = r["totales"] if r else None
    E = config.EMPRESA_NOMBRE
    from . import correo_html as H
    nombre = f"{MESES[m - 1]} {y}"
    parcial = date.today() <= date.fromisoformat(h)
    with db.conexion() as con:
        casos = {x[0]: x[1] for x in con.execute("SELECT estado, COUNT(*) FROM casos GROUP BY 1")}
    ctl = None
    if config.MOD_VENTAS:
        try:
            from .ventas import calcular_control
            ctl = calcular_control(d, min(h, (date.today() - timedelta(days=2)).isoformat()))
        except Exception:  # noqa: BLE001
            ctl = None

    if rt:
        primeros = [(f"Venta total {E}", H.pesos(rt["importe"]), f"{H.num(rt['boletos'])} boletos", None),
                    ("Conciliado con Payway", H.pct(t["pct_conciliado"]), H.pesos(t["conciliado"]), "ok"),
                    ("Resto de la venta", H.pesos(rt["resto"]), f"{H.pct(rt['pct_resto'], 1)} del total", "info")]
    else:
        primeros = [("Venta conciliable", H.pesos(t["venta_bruta"]), f"{H.num(t['operaciones'])} operaciones", None),
                    ("Conciliado con Payway", H.pct(t["pct_conciliado"]), H.pesos(t["conciliado"]), "ok"),
                    ("Sin presentación", H.pesos(t["sin_presentacion"]), "vendido y no presentado por Payway", "warn")]
    cuerpo = H.kpis(primeros + [
        ("Cobrado", H.pesos(t["cobrado"]), H.pct(t["pct_cobrado"], 1) + " del Importe Payway", "ok"),
        ("Neto liquidado", H.pesos(lt["neto"]), f"{H.num(lt['liquidaciones'])} liquidaciones", None),
        ("Descuentos", H.pesos(lt["total_descuentos"]), f"tasa efectiva {H.pct(lt['ted'])}", "warn"),
    ], 3)
    n = [0]

    def sec(titulo):  # numeración de secciones según los módulos de la instancia
        n[0] += 1
        return f"{n[0]}. {titulo}"
    if rt:
        cuerpo += _seccion_venta(H, sec(f"Venta de {E}"), r, rt, E)
    cuerpo += H.tarjeta(sec("Conciliación Payway"), H.tabla(["Concepto", "Importe"], [
        ["Venta conciliable", H.pesos(t["venta_bruta"])], ["Importe Payway", H.pesos(t["importe_payway"])],
        ["Diferencia neta (Importe Payway − venta)", H.pesos(t["diferencia_neta"])]]
        + [[f"· {j['concepto']}", H.pesos(j["importe"])] for j in t.get("justificacion", [])]
        + [["Cobrado (pagado por Payway)", H.pesos(t["cobrado"])], ["Pendiente de pago", H.pesos(t["pendiente"])]]
        + ([["Otros estados de pago", H.pesos(t["payway_otros"])]] if abs(t.get("payway_otros") or 0) >= 0.005 else [])
        + [
        ["Sin presentación", H.pesos(t["sin_presentacion"])]]
        + ([["Valores en revisión", H.pesos(t["en_revision"] or 0)]] if config.MOD_CONTRACARGOS else []), derecha=(1,))
        + "<div style='height:12px'></div>"
        + H.tabla(["Estado", "Operaciones", "Importe"],
                  [[H.pill(ESTADOS.get(x["estado"], x["estado"]), "ok" if x["estado"] == "CONCILIA" else "warn" if x["estado"] in ("SOLO_VENTA", "DIF_FECHA") else "bad" if x["estado"] in ("DIF_IMPORTE", "DUPLICADO") else "mu"),
                    H.num(x["operaciones"]), H.pesos(x["importe_cobrado"])] for x in k["por_estado"]], derecha=(1, 2)))
    return _resto_informe(H, sec, cuerpo, k, lt, c, a, casos, ctl, nombre, parcial, t, rt, E)


def _seccion_venta(H, titulo, r, rt, E):
    return H.tarjeta(titulo, H.tabla(["Concepto", "Boletos", "Importe"], [
        ["Venta total", H.num(rt["boletos"]), H.pesos(rt["importe"])],
        ["Pasa por la conciliación Payway", H.num(rt["boletos_conciliado"]), H.pesos(rt["conciliado"])],
        ["<b>Resto de la venta</b>", f"<b>{H.num(rt['boletos_resto'])}</b>", f"<b>{H.pesos(rt['resto'])}</b>"]], derecha=(1, 2))
        + "<div style='height:12px'></div>"
        + H.barras([(x["medio"], x["importe"], "#10b981" if x["conciliado"] else "#7c3aed") for x in r["por_medio"]])
        + "<div style='height:14px'></div>"
        + H.tabla(["Canal de venta", "Boletos", "Importe", "Se concilia con Payway"],
                  [[H.e(x["canal"]), H.num(x["boletos"]), H.pesos(x["importe"]), H.pesos(x["conciliado"] or 0)] for x in r.get("por_canal", [])],
                  derecha=(1, 2, 3)),
        f"Toda la venta de los transportistas de {E}. Verde: se concilia con Payway. Violeta: resto (Mercado Pago, Naranja, American Express, Cabal, efectivo, otros).")


def _resto_informe(H, sec, cuerpo, k, lt, c, a, casos, ctl, nombre, parcial, t, rt, E):
    BUCK = {1: "0 a 1 día", 2: "2 a 7 días", 3: "Más de 7 días", 4: "Sin fecha de cobro"}
    cuerpo += H.tarjeta(sec("Plazos de cobro"), H.barras([(BUCK.get(b["bucket"], "—"), b["importe_cobrado"],
                        "#0891b2" if b["bucket"] in (1, 2) else "#7c3aed" if b["bucket"] == 3 else "#f59e0b") for b in k["buckets"]])
                        + f"<div style='font-size:15px;color:#64748b;margin-top:10px'>Plazo promedio {str(k['plazo'].get('promedio') or '—').replace('.', ',')} días · máximo {int(k['plazo']['maximo']) if k['plazo'].get('maximo') is not None else '—'} días.</div>")
    cuerpo += H.tarjeta(sec("Liquidaciones y descuentos"), H.tabla(["Concepto", "Importe"], [
        ["Bruto liquidado", H.pesos(lt["pagado"])], ["Comisión", H.pesos(lt["impret"])], ["Ingresos Brutos", H.pesos(lt["iibb"])],
        ["Débitos y créditos", H.pesos(lt["imp_db_cr"])], ["Retenciones de IVA", H.pesos(lt["ret_iva"])],
        ["Costo de cuotas", H.pesos(lt["costo_cuoemi"])], ["Percepciones", H.pesos(lt["percepciones"])],
        ["<b>Total descuentos</b>", f"<b>{H.pesos(lt['total_descuentos'])}</b>"], ["<b>Neto liquidado</b>", f"<b>{H.pesos(lt['neto'])}</b>"],
        ["Tasa efectiva", H.pct(lt["ted"])],
        ["Control de cierre", H.pill("Todas cierran", "ok") if not lt["sin_cierre"] else H.pill(f"{lt['sin_cierre']} sin cerrar", "bad")]], derecha=(1,)))
    cuerpo += H.tarjeta(sec("Costo real por medio de pago"), H.tabla(["Medio", "Ventas", "Costo real", "Retenciones"],
                        [[f"{x['familia']}{' · ' + str(x['cuotas']) + ' cuotas' if x['cuotas'] > 1 else ''}", H.pesos(x["importe"]),
                          H.pct(x["tasa"]), H.pct(x["tasa_retenciones"])] for x in c["filas"]], derecha=(1, 2, 3)),
                        "Costo real: comisión y costo de cuotas. Retenciones: se toman a cuenta de impuestos. Estimado por prorrateo de cada liquidación.")
    aud = (H.tabla(["Liquidación", "Tipo", "Detalle", "Importe"], [[x["nro_liq"], H.pill(x["tipo"], "bad"), H.e(x["detalle"]), H.pesos(x["importe"])]
                                                                 for x in a["hallazgos"][:25]], derecha=(3,))
           if a["hallazgos"] else "<div style='font-size:16px'>" + H.pill("Sin hallazgos", "ok") + "</div>")
    nota_aud = ("Comisiones contra tasas pactadas, retenciones de IIBB y cierre." if a.get("hay_pactadas")
                else "Retenciones de IIBB y cierre. Para auditar comisiones hay que cargar las tasas pactadas con Payway.")
    cuerpo += H.tarjeta(sec("Auditoría de aranceles"), aud, nota_aud)
    gest = [["Casos pendientes", H.num(casos.get("Pendiente", 0))], ["Casos en reclamo", H.num(casos.get("En reclamo", 0))],
            ["Casos resueltos", H.num(casos.get("Resuelto", 0))]]
    if ctl:
        for ch in ctl["chequeos"]:
            if ch["id"] in ("fuera", "dias", "transp"):
                gest.append([H.e(ch["titulo"]), H.pill(H.num(ch["cantidad"]), "ok" if not ch["cantidad"] else ("bad" if ch["nivel"] == "bad" else "warn"))])
    cuerpo += H.tarjeta(sec("Gestión y control"), H.tabla(["Concepto", "Cantidad"], gest, derecha=(1,)))
    html = H.pagina(f"Informe mensual · {nombre}",
                    f"Generado el {datetime.now().strftime('%d/%m/%Y %H:%M')}" + (" · el mes todavía no cerró: datos hasta hoy" if parcial else " · mes cerrado"),
                    cuerpo, config.URL_PUBLICA)
    if rt:
        texto = (f"Informe mensual {nombre}\nVenta total: {_p(rt['importe'])}\nConciliable: {_p(rt['conciliado'])}\nResto: {_p(rt['resto'])}\n"
                 f"Cobrado: {_p(t['cobrado'])}\nPendiente: {_p(t['pendiente'])}\nNeto liquidado: {_p(lt['neto'])}\n{config.URL_PUBLICA}")
    else:
        texto = (f"Informe mensual {nombre}\nVenta conciliable: {_p(t['venta_bruta'])}\nConciliado: {_p(t['conciliado'])}\n"
                 f"Cobrado: {_p(t['cobrado'])}\nPendiente: {_p(t['pendiente'])}\nNeto liquidado: {_p(lt['neto'])}\n{config.URL_PUBLICA}")
    return {"asunto": f"Conciliador {E} - informe mensual {nombre}", "html": html, "texto": texto}


def enviar_informe(mes: str, dest=None):
    from .extras import destinatarios
    dest = dest or destinatarios("informe_destinatarios")
    inf = armar_informe(mes)
    enviar_correo(dest, inf["asunto"], inf["html"], inf["texto"])
    return dest


def corresponde_hoy(momento: str, ahora: datetime):
    """ultimo_dia: el último día del mes, en la corrida de la noche (mes en curso).
       primer_dia: el día 1, en la corrida de la mañana (mes anterior completo)."""
    hoy = ahora.date()
    if momento == "primer_dia":
        if hoy.day == 1 and ahora.hour < 12:
            prev = hoy - timedelta(days=1)
            return prev.strftime("%Y-%m")
        return None
    ultimo = calendar.monthrange(hoy.year, hoy.month)[1]
    if hoy.day == ultimo and ahora.hour >= 18:
        return hoy.strftime("%Y-%m")
    return None


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--mes")
    p.add_argument("--forzar", action="store_true")
    a = p.parse_args()
    db.init_db()
    with db.conexion() as con:
        activo = _cfg(con, "informe_activo", "1") == "1"
        momento = _cfg(con, "informe_momento", "ultimo_dia")
        ya = _cfg(con, "informe_ultimo_mes")
    mes = a.mes if a.forzar and a.mes else corresponde_hoy(momento, datetime.now())
    if not a.forzar and (not activo or not mes or mes == ya):
        print("No corresponde enviar ahora"); return
    if not smtp_listo():
        print("Correo no configurado"); return
    try:
        dest = enviar_informe(mes)
        print("Informe", mes, "enviado a", dest)
        with db.conexion() as con:
            con.execute("INSERT OR REPLACE INTO config VALUES ('informe_ultimo_mes', ?)", (mes,))
            con.execute("INSERT OR REPLACE INTO config VALUES ('informe_ultimo_envio', ?)", (datetime.now().strftime("%Y-%m-%d %H:%M:%S"),))
            con.execute("INSERT OR REPLACE INTO config VALUES ('informe_ultimo_error', '')")
    except Exception as e:  # noqa: BLE001
        print("Error:", e)
        with db.conexion() as con:
            con.execute("INSERT OR REPLACE INTO config VALUES ('informe_ultimo_error', ?)", (f"{datetime.now():%Y-%m-%d %H:%M} {str(e)[:300]}",))


if __name__ == "__main__":
    main()
