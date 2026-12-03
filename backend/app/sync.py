"""Proceso de sincronizacion: llama al SP por tramos y actualiza la base propia (ventana movil).

Uso:
  python -m app.sync                      -> ventana completa (VENTANA_DIAS hacia atras, en tramos de TRAMO_DIAS)
  python -m app.sync --desde 2026-10-01 --hasta 2026-10-21
  python -m app.sync --csv archivo.csv    -> carga un CSV exportado del SP (pruebas)
"""
import argparse
import csv
import datetime as dt
import decimal
import fcntl
import gc
import sys
import time
from collections import defaultdict

from . import config, db

ESTADO_CAMPOS = ("estado_conciliacion", "estado_pago", "estadoTicket")


# v25: nombres de forma de pago para mostrar. El sistema de pasajes usa códigos internos; acá se traducen al nombre
# que usa el área comercial. Se aplican al cargar (venta y conciliación) y db.init_db() traduce lo ya guardado.
# Clave en minúsculas. Para sumar otra traducción, agregar una línea y desplegar.
NOMBRES_FORMA_PAGO = {
    "modolus": "MODO",
    "modo plusmar": "MODO",   # v26: nombre que usó la v25; se pasa a "MODO" (pedido de Ailen, 10/11/2026)
}


def nombre_forma_pago(v):
    return NOMBRES_FORMA_PAGO.get(v.strip().lower(), v) if isinstance(v, str) else v


def _ahora():
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _norm_valor(col, v):
    if v is None:
        return None
    if isinstance(v, decimal.Decimal):
        v = float(v)
    elif isinstance(v, (dt.datetime,)):
        v = v.strftime("%Y-%m-%d %H:%M:%S")
    elif isinstance(v, dt.date):
        v = v.strftime("%Y-%m-%d")
    elif isinstance(v, bytes):
        v = v.decode("utf-8", "replace")
    if isinstance(v, str):
        v = v.strip()
        if v == "" or v.upper() == "NULL":
            return None
        if v.endswith(".0") and len(v) == 21 and v[4] == "-":   # '2026-10-05 18:48:00.0'
            v = v[:-2]
    if col == "formaPago":
        v = nombre_forma_pago(v)
    if col in db.NUM_COLS:
        try:
            return float(v)
        except (TypeError, ValueError):
            return None
    return v


def normalizar_fila(raw: dict) -> dict:
    f = {c: _norm_valor(c, raw.get(c)) for c in db.SP_COLS}
    fv = f.get("fechaVenta") or f.get("fecha_compra_payway") or ""
    f["fecha_base"] = fv[:10] if fv else None
    tipo = f.get("tipo_operacion") or ""
    f["op_key"] = f"{f.get('orderIdgral')}|{tipo}|{int(f['id_payway']) if f.get('id_payway') else 0}"
    f["hist_key"] = f"{f.get('orderIdgral')}|{tipo}|{f.get('Boletos') or 'P'}"
    return f


def _una_vez(filas, clave, campos, flag):
    """Deja cada campo con su valor en la primera fila del grupo y 0 en las demas (sin duplicar sumas)."""
    grupos = defaultdict(list)
    for f in filas:
        k = f.get(clave)
        if k:
            grupos[k].append(f)
        else:
            f[flag] = 0
    for k, g in grupos.items():
        g.sort(key=lambda r: (str(r.get("Boletos") or ""), r["id_conciliacion"]))
        for c in campos:
            vals = [r[c] for r in g if r.get(c) not in (None, 0, 0.0)]
            todos_null = all(r.get(c) is None for r in g)
            valor = max(vals, key=abs) if vals else (None if todos_null else 0.0)
            for i, r in enumerate(g):
                r[c] = valor if i == 0 else (None if todos_null else 0.0)
        for i, r in enumerate(g):
            r[flag] = 1 if i == 0 else 0
    return grupos


def _s(*vals):
    return round(sum(v or 0.0 for v in vals), 2)


def armar_liquidaciones(grupos_liq):
    out = []
    ahora = _ahora()
    for nro, g in grupos_liq.items():
        p = g[0]
        fechas = sorted(r["fecha_liquidacion"] for r in g if r.get("fecha_liquidacion"))
        pagos = sorted(r["fecha_de_pago"] for r in g if r.get("fecha_de_pago"))
        iva = _s(p.get("iva1_xlj"), p.get("iva2_xlj"))
        ret_iva = _s(p.get("retiva_cuo1"), p.get("retiva_cuo2"), p.get("retiva_pex1"), p.get("retiva_pex2"),
                     p.get("retiva_d1"), p.get("retiva_d2"), p.get("retiva_esp"))
        iibb = _s(*(p.get(c) for c in ("ret_ingbru", "ret_ingbru2", "ret_ingbru3", "ret_ingbru4", "ret_ingbru5", "ret_ingbru6")))
        cargos = _s(p.get("cargo_pex"), p.get("imp_serv"))
        total = _s(p.get("costo_cuoemi"), iva, ret_iva, iibb, p.get("percep_ba"), cargos, p.get("impret"), p.get("imp_db_cr"))
        out.append({
            "nro_liq": nro, "fecha_liquidacion": fechas[0] if fechas else None,
            "fecha_de_pago": pagos[0] if pagos else None, "nro_comercio": p.get("nro_comercio"),
            "pagado": p.get("Pagado"), "bruto": p.get("importe_bruto_payway"), "neto": p.get("impneto"),
            "costo_cuoemi": p.get("costo_cuoemi"), "iva": iva, "ret_iva": ret_iva, "iibb": iibb,
            "percepciones": p.get("percep_ba"), "cargos": cargos, "impret": p.get("impret"),
            "imp_db_cr": p.get("imp_db_cr"), "total_descuentos": total, "dif_cierre": p.get("dif_cierre_liq"),
            "cant_operaciones": len({r["op_key"] for r in g}), "actualizado_en": ahora,
        })
    return out


def acumular(vistos: dict, filas_raw, ventana_desde: str, ventana_hasta: str):
    """Normaliza un tramo y lo suma a `vistos` (deduplicado por id). El tramo crudo se puede descartar enseguida."""
    for raw in filas_raw:
        f = normalizar_fila(raw)
        if f.get("id_conciliacion") and f.get("fecha_base") and ventana_desde <= f["fecha_base"] <= ventana_hasta:
            vistos[f["id_conciliacion"]] = f


def procesar(filas_raw, ventana_desde: str, ventana_hasta: str, corrida_id, con):
    vistos = {}
    acumular(vistos, filas_raw, ventana_desde, ventana_hasta)
    return procesar_vistos(vistos, ventana_desde, ventana_hasta, corrida_id, con)


def procesar_vistos(vistos: dict, ventana_desde: str, ventana_hasta: str, corrida_id, con):
    """Deduplica operaciones y liquidaciones y reemplaza en la base propia todo lo que cae dentro de la ventana."""
    filas = list(vistos.values())
    _una_vez(filas, "op_key", db.OP_FIELDS, "es_fila_operacion")
    grupos_liq = _una_vez(filas, "nro_liq", db.LIQ_FIELDS, "es_fila_liquidacion")
    liqs = armar_liquidaciones(grupos_liq)

    # historial de cambios de estado
    previo = {}
    for r in con.execute(
            "SELECT hist_key, orderIdgral, localizador, Boletos, tipo_operacion, estado_conciliacion, estado_pago, "
            "estadoTicket FROM conciliacion_todo WHERE fecha_base BETWEEN ? AND ?", (ventana_desde, ventana_hasta)):
        previo[r["hist_key"]] = dict(r)
    ahora = _ahora()
    cambios = []
    for f in filas:
        ant = previo.get(f["hist_key"])
        if not ant:
            continue
        for campo in ESTADO_CAMPOS:
            if (ant.get(campo) or "") != (f.get(campo) or ""):
                cambios.append((ahora, f["hist_key"], f.get("orderIdgral"), f.get("localizador"), f.get("Boletos"),
                                f.get("tipo_operacion"), campo, ant.get(campo), f.get(campo), corrida_id))

    cols = db.SP_COLS + ["fecha_base", "hist_key", "op_key", "cargado_en"]
    ph = ",".join("?" * len(cols))
    con.execute("DELETE FROM conciliacion_todo WHERE fecha_base BETWEEN ? AND ?", (ventana_desde, ventana_hasta))
    con.executemany(
        f'INSERT OR REPLACE INTO conciliacion_todo ({",".join(chr(34) + c + chr(34) for c in cols)}) VALUES ({ph})',
        [[f.get(c) for c in db.SP_COLS] + [f["fecha_base"], f["hist_key"], f["op_key"], ahora] for f in filas])
    if cambios:
        con.executemany(
            "INSERT INTO conciliacion_historial (detectado_en, hist_key, orderIdgral, localizador, Boletos, "
            "tipo_operacion, campo, valor_anterior, valor_nuevo, corrida_id) VALUES (?,?,?,?,?,?,?,?,?,?)", cambios)
    if liqs:
        lc = list(liqs[0].keys())
        con.executemany(
            f"INSERT OR REPLACE INTO liquidaciones ({','.join(lc)}) VALUES ({','.join('?' * len(lc))})",
            [[l[c] for c in lc] for l in liqs])
    if liqs:
        # la cantidad de operaciones se cuenta sobre todo lo guardado (la carga rápida trae solo una parte)
        con.executemany("""UPDATE liquidaciones SET cant_operaciones =
                             (SELECT COUNT(DISTINCT op_key) FROM conciliacion_todo WHERE nro_liq = ?) WHERE nro_liq = ?""",
                        [(l["nro_liq"], l["nro_liq"]) for l in liqs])
    sin_cierre = sum(1 for l in liqs if l["dif_cierre"] is not None and abs(l["dif_cierre"]) >= 0.01)
    return {"filas": len(filas), "cambios": len(cambios), "liquidaciones": len(liqs), "liq_sin_cierre": sin_cierre}


# ------------------------------------------------------------------ procesamiento por tramos (poca memoria)
STAGE_COLS = db.SP_COLS + ["fecha_base", "hist_key", "op_key"]
_Q = lambda c: chr(34) + c + chr(34)  # noqa: E731


def acumular_stage(con, filas_raw, ventana_desde: str, ventana_hasta: str):
    """Normaliza un tramo y lo guarda en conciliacion_stage. No queda nada del tramo en memoria."""
    lote, n = [], 0
    sql = f'INSERT INTO conciliacion_stage ({",".join(_Q(c) for c in STAGE_COLS)}) VALUES ({",".join("?" * len(STAGE_COLS))})'
    for raw in filas_raw:
        f = normalizar_fila(raw)
        if f.get("id_conciliacion") and f.get("fecha_base") and ventana_desde <= f["fecha_base"] <= ventana_hasta:
            lote.append([f.get(c) for c in STAGE_COLS])
            if len(lote) >= 2000:
                con.executemany(sql, lote); n += len(lote); lote = []
    if lote:
        con.executemany(sql, lote); n += len(lote)
    return n


def _grupos(con, clave, campos, extra=()):
    """Recorre el stage agrupado por `clave`, de a un grupo por vez."""
    cols = ["rowid", clave, "Boletos", "id_conciliacion"] + list(campos) + list(extra)
    # se leen tuplas livianas (solo las columnas necesarias) y se arma un dict únicamente para el grupo en curso
    filas = con.execute(f'SELECT {",".join(_Q(c) if c != "rowid" else c for c in cols)} FROM conciliacion_stage '
                        f'ORDER BY {_Q(clave)} IS NULL, {_Q(clave)}, IFNULL("Boletos", \'\'), id_conciliacion').fetchall()
    actual, grupo = object(), []
    for r in filas:
        d = dict(zip(cols, r))
        if d[clave] != actual and grupo:
            yield actual, grupo
            grupo = []
        actual = d[clave]
        grupo.append(d)
    if grupo:
        yield actual, grupo


def _una_vez_stage(con, clave, campos, flag, liq=False):
    """Igual que _una_vez pero sobre el stage: valor en la primera fila del grupo, 0 en las demás."""
    extra = ("fecha_liquidacion", "fecha_de_pago", "nro_comercio", "op_key") if liq else ()
    sets = ", ".join(f"{_Q(c)}=?" for c in campos)
    upd = f"UPDATE conciliacion_stage SET {sets}, {flag}=? WHERE rowid=?"
    lote, liqs = [], []
    for k, g in _grupos(con, clave, campos, extra):
        if k is None or k == "":
            lote.extend([[r[c] for c in campos] + [0, r["rowid"]] for r in g])
        else:
            for c in campos:
                vals = [r[c] for r in g if r.get(c) not in (None, 0, 0.0)]
                todos_null = all(r.get(c) is None for r in g)
                valor = max(vals, key=abs) if vals else (None if todos_null else 0.0)
                for i, r in enumerate(g):
                    r[c] = valor if i == 0 else (None if todos_null else 0.0)
            for i, r in enumerate(g):
                lote.append([r[c] for c in campos] + [1 if i == 0 else 0, r["rowid"]])
            if liq:
                liqs.extend(armar_liquidaciones({k: g}))
        if len(lote) >= 3000:
            con.executemany(upd, lote); lote = []
    if lote:
        con.executemany(upd, lote)
    return liqs


def ajustes_stage(con):
    """v47 (análisis de Rodrigo, doc 5, 25/11/2026), antes de guardar la ventana:
    1) Las ventas pagadas por MODO con Amex o Cabal (reconocidas por el BIN, porque MODO no llena detallePago) salen de la
       conciliación, igual que las Amex/Cabal pagadas por Decidir: no las liquida Payway. Solo filas sin nada de Payway.
    2) Venta y anulación del mismo localizador que quedaron con números de orden distintos, suman cero y no tienen nada
       en Payway: se autoconcilian (igual que cuando comparten orden).
    3) (v48) Orden toda en DIF_IMPORTE cuyos boletos suman exacto lo de Payway: CONCILIA.
    0) (v54) Antes que todo: operación de Payway partida por el corte de tramos (_payway_partido_por_tramo)."""
    n_partido = _payway_partido_por_tramo(con)   # v54
    marcas = [f"substr(REPLACE(IFNULL(NroTarj,''),' ',''),1,2) IN ({','.join('?' * len(config.AMEX_PREFIJOS))})"] if config.AMEX_PREFIJOS else []
    bines6 = list(config.CABAL_BINES) + list(config.NARANJA_BINES)   # v51: Naranja por MODO, igual que Cabal
    if bines6:
        marcas.append(f"substr(REPLACE(IFNULL(NroTarj,''),' ',''),1,6) IN ({','.join('?' * len(bines6))})")
    n_fuera = 0
    if marcas:
        cur = con.execute(f"""DELETE FROM conciliacion_stage WHERE UPPER(IFNULL(formaPago,'')) LIKE '%MODO%'
                AND estado_conciliacion = 'SOLO_VENTA' AND ABS(IFNULL(importe_payway,0)) < 0.005 AND ({' OR '.join(marcas)})""",
                          list(config.AMEX_PREFIJOS) + bines6)
        n_fuera = cur.rowcount
    con.execute("DROP TABLE IF EXISTS temp.loc_comp")
    con.execute("""CREATE TEMP TABLE loc_comp AS
        SELECT loc FROM (
          SELECT COALESCE(NULLIF(TRIM(s.localizador),''),
                          (SELECT v.localizador FROM ventas_plusmar_todo v WHERE v.orderIdgral = s.orderIdgral
                             AND IFNULL(v.localizador,'') <> '' LIMIT 1)) loc,
                 COUNT(*) n, SUM(IFNULL(s.importeCobrado,0)) t, SUM(ABS(IFNULL(s.importe_payway,0))) p,
                 MIN(IFNULL(s.importeCobrado,0)) mi, MAX(IFNULL(s.importeCobrado,0)) ma
          FROM conciliacion_stage s WHERE s.estado_conciliacion = 'SOLO_VENTA' GROUP BY 1)
        WHERE loc IS NOT NULL AND n >= 2 AND ABS(t) < 0.01 AND p < 0.01 AND mi < 0 AND ma > 0""")
    cur = con.execute("""UPDATE conciliacion_stage SET estado_conciliacion = 'autoconciliado_Venta', diferencia_importe = 0
        WHERE estado_conciliacion = 'SOLO_VENTA' AND COALESCE(NULLIF(TRIM(localizador),''),
              (SELECT v.localizador FROM ventas_plusmar_todo v WHERE v.orderIdgral = conciliacion_stage.orderIdgral
                 AND IFNULL(v.localizador,'') <> '' LIMIT 1)) IN (SELECT loc FROM temp.loc_comp)""")
    n_comp = cur.rowcount
    con.execute("DROP TABLE IF EXISTS temp.loc_comp")
    # 3) v48 (Rodrigo, caso VoyenBus MW2R0YWH-9VNI2; 135 devoluciones en PLUSMAR del 30/06 al 18/09/2026): TOL guardó en
    #    la cabecera de la venta (importeTarj, que es lo que suma el cruce) un importe distinto del cobrado, y la orden queda
    #    entera en DIF_IMPORTE aunque la suma de sus boletos da al centavo lo de Payway. Si TODOS los renglones de la orden
    #    y tipo están en DIF_IMPORTE y los boletos suman exacto lo de Payway, la orden queda CONCILIA.
    cur = con.execute("""UPDATE conciliacion_stage SET estado_conciliacion = 'CONCILIA', diferencia_importe = 0
        WHERE estado_conciliacion = 'DIF_IMPORTE' AND (IFNULL(orderIdgral,''), IFNULL(tipo_operacion,'')) IN (
          SELECT IFNULL(orderIdgral,''), IFNULL(tipo_operacion,'') FROM conciliacion_stage
          WHERE IFNULL(orderIdgral,'') <> ''
          GROUP BY IFNULL(orderIdgral,''), IFNULL(tipo_operacion,'')
          HAVING SUM(estado_conciliacion = 'DIF_IMPORTE') = COUNT(*)
             AND ABS(SUM(IFNULL(importeCobrado,0)) - SUM(IFNULL(importe_payway,0))) < 0.01)""")
    n_cierran = cur.rowcount
    n_sin_site = _sin_site_por_tarjeta(con)          # v51
    n_loc = _venta_sin_orden_por_localizador(con)    # v51
    return {"payway_partido_tramo": n_partido, "otra_procesadora_modo": n_fuera, "compensadas_localizador": n_comp,
            "dif_importe_cierran": n_cierran, "sin_site_por_tarjeta": n_sin_site, "venta_sin_orden_por_localizador": n_loc}


def _payway_partido_por_tramo(con):
    """v54 (tarjeta "Conciliadas sin diferencia" de octubre en -152.460, verificado el 02/12/2026 llamando al SP partido y
    junto): la sincronización llama al SP en tramos de TRAMO_DIAS. Si la fecha de Payway de una operación cae en un tramo y
    la de su venta en el siguiente, el tramo sin la venta devuelve la operación como SOLO_PAYWAY suelto (sin boleto ni
    venta) y el otro tramo la devuelve con su venta; con ids distintos, al juntar los tramos quedan las dos. Con el rango
    entero el SP devuelve solo la de la venta. Se saca el SOLO_PAYWAY suelto cuando su misma operación de Payway (op_key:
    orden, tipo e id_payway) está en otro renglón con boleto: el resultado queda igual al del SP con el rango entero y el
    importe de Payway lo toma ese renglón (_una_vez_stage), sin cambiar el total."""
    cur = con.execute("""DELETE FROM conciliacion_stage WHERE estado_conciliacion = 'SOLO_PAYWAY'
          AND IFNULL(Boletos,'') = '' AND importeCobrado IS NULL AND IFNULL(id_payway,0) <> 0
          AND op_key IN (SELECT op_key FROM conciliacion_stage
                         WHERE estado_conciliacion <> 'SOLO_PAYWAY' AND IFNULL(Boletos,'') <> '')""")
    return cur.rowcount


def _tarjeta_corta(t):
    d = "".join(ch for ch in str(t or "") if ch.isdigit())
    return (d[:6] + "|" + d[-4:]) if len(d) >= 10 else None


def _sin_site_por_tarjeta(con):
    """v51 (análisis de Facundo, 27/11/2026): Payway informa parte de una devolución como un movimiento aparte SIN número
    de operación (SIN_SITE). La devolución de la orden queda con un faltante y el SIN_SITE como 'Solo en Payway'.
    Se engancha cuando la tarjeta del SIN_SITE (6 primeros y 4 últimos) es la misma que la de la VENTA de la orden, a la
    orden le falta devolución por al menos ese importe, y hay UNA sola orden candidata (y ese SIN_SITE es el único de esa
    tarjeta e importe). El importe de Payway pasa al primer renglón de la devolución de la orden y el SIN_SITE se quita
    (Payway total igual). Si cierra, CONCILIA; si no, queda la diferencia real."""
    sin = con.execute("""SELECT rowid, tarjeta_payway, importe_payway, fecha_base FROM conciliacion_stage
        WHERE orderIdgral LIKE 'SIN_SITE:%' AND estado_conciliacion = 'SOLO_PAYWAY' AND tipo_operacion = 'Devolucion'
          AND IFNULL(importe_payway,0) < 0""").fetchall()
    if not sin:
        return 0
    ords = con.execute("""SELECT orderIdgral, SUM(IFNULL(importeCobrado,0)) v, SUM(IFNULL(importe_payway,0)) p, MIN(fecha_base) f
        FROM conciliacion_stage WHERE tipo_operacion = 'Devolucion' AND estado_conciliacion IN ('DIF_IMPORTE','SOLO_VENTA')
          AND IFNULL(orderIdgral,'') <> '' AND orderIdgral NOT LIKE 'SIN_SITE:%'
        GROUP BY orderIdgral HAVING SUM(IFNULL(importeCobrado,0)) - SUM(IFNULL(importe_payway,0)) < -0.005""").fetchall()
    cand = {}
    for o, v, p, f in ords:
        tj = set()
        for (nt,) in con.execute("SELECT DISTINCT NroTarj FROM ventas_plusmar_todo WHERE orderIdgral = ? AND IFNULL(NroTarj,'') <> ''", (o,)):
            c = _tarjeta_corta(nt)
            if c:
                tj.add(c)
        for c in tj:
            cand.setdefault(c, []).append((o, round(v - p, 2), f))
    usados, n = set(), 0
    por_clave = {}
    for rid, tp, imp, f in sin:
        por_clave.setdefault((_tarjeta_corta(tp), round(imp, 2)), []).append(rid)
    for rid, tp, imp, f in sin:
        c = _tarjeta_corta(tp)
        if not c or len(por_clave.get((c, round(imp, 2)), [])) != 1:
            continue
        opc = [x for x in cand.get(c, []) if x[1] <= round(imp, 2) + 0.005 and x[0] not in usados]
        if len(opc) != 1:
            continue
        o, falta, _ = opc[0]
        # v52: solo los renglones de la devolución que tenían diferencia (no se tocan los ya conciliados de la orden)
        pend = "orderIdgral = ? AND tipo_operacion = 'Devolucion' AND estado_conciliacion IN ('DIF_IMPORTE','SOLO_VENTA')"
        prim = con.execute(f"""SELECT rowid FROM conciliacion_stage WHERE {pend}
            ORDER BY IFNULL(importe_payway,0) <> 0 DESC, Boletos LIMIT 1""", (o,)).fetchone()
        if not prim:
            continue
        con.execute("UPDATE conciliacion_stage SET importe_payway = IFNULL(importe_payway,0) + ? WHERE rowid = ?", (imp, prim[0]))
        cierra = abs(falta - imp) < 0.01
        # si no cierra, ya tiene Payway: queda DIF_IMPORTE (no "solo en ventas")
        con.execute(f"""UPDATE conciliacion_stage SET regla_match = 'SIN_SITE_TARJETA',
            estado_conciliacion = '{"CONCILIA" if cierra else "DIF_IMPORTE"}'{", diferencia_importe = 0" if cierra else ""}
            WHERE {pend}""", (o,))
        con.execute("DELETE FROM conciliacion_stage WHERE rowid = ?", (rid,))
        usados.add(o)
        n += 1
    return n


def _venta_sin_orden_por_localizador(con):
    """v51 (MWRYHXPI-3V37A): venta cargada por una operadora SIN número de orden (no entra al cruce) y cobro de Payway
    informado con el localizador como orden ('Solo en Payway'). Si la suma de las ventas sin orden de ese localizador da
    exacto lo de Payway, el renglón de Payway queda CONCILIA con la venta (importe y boletos)."""
    n = 0
    for rid, loc, pw in con.execute("""SELECT rowid, orderIdgral, importe_payway FROM conciliacion_stage
            WHERE estado_conciliacion = 'SOLO_PAYWAY' AND tipo_operacion = 'Venta' AND orderIdgral NOT LIKE 'SIN_SITE:%'
              AND IFNULL(importe_payway,0) > 0""").fetchall():
        r = con.execute("""SELECT COUNT(*), SUM(IFNULL(importeCobrado,0)), GROUP_CONCAT(boleto) FROM ventas_plusmar_todo
            WHERE TRIM(localizador) = TRIM(?) AND IFNULL(TRIM(orderIdgral),'') = '' AND estadoTicket = 'Venta'""", (loc,)).fetchone()
        if not r or not r[0] or abs((r[1] or 0) - pw) >= 0.01:
            continue
        con.execute("""UPDATE conciliacion_stage SET estado_conciliacion = 'CONCILIA', importeCobrado = ?, localizador = ?,
            Boletos = ?, diferencia_importe = 0, regla_match = 'LOCALIZADOR_SIN_ORDEN' WHERE rowid = ?""",
                    (round(r[1], 2), loc, (r[2] or "")[:250], rid))
        n += 1
    return n


def procesar_stage(con, ventana_desde: str, ventana_hasta: str, corrida_id):
    """Deduplica, normaliza y reemplaza la ventana usando el stage (mismo resultado que procesar_vistos)."""
    con.execute("DELETE FROM conciliacion_stage WHERE rowid NOT IN "
                "(SELECT MAX(rowid) FROM conciliacion_stage GROUP BY id_conciliacion)")
    ajustes = ajustes_stage(con)   # v47
    _una_vez_stage(con, "op_key", db.OP_FIELDS, "es_fila_operacion")
    liqs = _una_vez_stage(con, "nro_liq", db.LIQ_FIELDS, "es_fila_liquidacion", liq=True)
    ahora = _ahora()
    # historial de cambios de estado (contra la última fila guardada de cada hist_key)
    cambios = 0
    # última fila guardada de cada hist_key de la ventana: se arma una sola vez, con índice, y se cruza por clave
    con.execute("DROP TABLE IF EXISTS temp.previo")
    con.execute("""CREATE TEMP TABLE previo AS SELECT hist_key, MAX(rowid) AS fila FROM conciliacion_todo
                   WHERE fecha_base BETWEEN ? AND ? AND hist_key IS NOT NULL GROUP BY hist_key""", (ventana_desde, ventana_hasta))
    con.execute("CREATE INDEX temp.ix_previo ON previo(hist_key)")
    for campo in ESTADO_CAMPOS:
        cur = con.execute(f"""
            INSERT INTO conciliacion_historial (detectado_en, hist_key, orderIdgral, localizador, Boletos, tipo_operacion,
                                                campo, valor_anterior, valor_nuevo, corrida_id)
            SELECT ?, s.hist_key, s.orderIdgral, s.localizador, s.Boletos, s.tipo_operacion, ?, p.{_Q(campo)}, s.{_Q(campo)}, ?
            FROM conciliacion_stage s
            JOIN previo v ON v.hist_key = s.hist_key
            JOIN conciliacion_todo p ON p.rowid = v.fila
            WHERE IFNULL(p.{_Q(campo)}, '') <> IFNULL(s.{_Q(campo)}, '')""",
                          (ahora, campo, corrida_id))
        cambios += cur.rowcount
    con.execute("DROP TABLE IF EXISTS temp.previo")
    cols = STAGE_COLS + ["cargado_en"]
    con.execute("DELETE FROM conciliacion_todo WHERE fecha_base BETWEEN ? AND ?", (ventana_desde, ventana_hasta))
    con.execute(f'INSERT OR REPLACE INTO conciliacion_todo ({",".join(_Q(c) for c in cols)}) '
                f'SELECT {",".join(_Q(c) for c in STAGE_COLS)}, ? FROM conciliacion_stage', (ahora,))
    n = con.execute("SELECT COUNT(*) FROM conciliacion_stage").fetchone()[0]
    con.execute("DELETE FROM conciliacion_stage")
    if liqs:
        lc = list(liqs[0].keys())
        con.executemany(f"INSERT OR REPLACE INTO liquidaciones ({','.join(lc)}) VALUES ({','.join('?' * len(lc))})",
                        [[l[c] for c in lc] for l in liqs])
        con.executemany("""UPDATE liquidaciones SET cant_operaciones =
                             (SELECT COUNT(DISTINCT op_key) FROM conciliacion_todo WHERE nro_liq = ?) WHERE nro_liq = ?""",
                        [(l["nro_liq"], l["nro_liq"]) for l in liqs])
    sin_cierre = sum(1 for l in liqs if l["dif_cierre"] is not None and abs(l["dif_cierre"]) >= 0.01)
    return {"filas": n, "cambios": cambios, "liquidaciones": len(liqs), "liq_sin_cierre": sin_cierre, **ajustes}


def traer_tramo(desde: dt.date, hasta: dt.date):
    import pymysql
    con = pymysql.connect(host=config.DB_HOST, port=config.DB_PORT, user=config.DB_USER, password=config.DB_PASS,
                          database=config.DB_NAME, charset="utf8mb4", cursorclass=pymysql.cursors.DictCursor,
                          connect_timeout=20, read_timeout=900)
    try:
        with con.cursor() as cur:
            cur.callproc(config.SP_NAME, (config.EMPRESA, desde.isoformat(), hasta.isoformat(), "venta",
                                          None, None, config.TOL_IMPORTE, config.TOL_DIAS, "detalle"))
            filas = list(cur.fetchall())
            while cur.nextset():
                pass
        return filas
    finally:
        con.close()


# ------------------------------------------------------------------ venta completa de PLUSMAR
def traer_ventas_tramo(desde: dt.date, hasta: dt.date):
    import pymysql
    con = pymysql.connect(host=config.DB_HOST, port=config.DB_PORT, user=config.DB_USER, password=config.DB_PASS,
                          database=config.DB_NAME, charset="utf8mb4", cursorclass=pymysql.cursors.DictCursor,
                          connect_timeout=20, read_timeout=900)
    try:
        with con.cursor() as cur:
            cur.callproc(config.SP_VENTAS, (desde.isoformat(), hasta.isoformat(), config.COMERCIO_VENTAS))
            filas = list(cur.fetchall())
            while cur.nextset():
                pass
        return filas
    finally:
        con.close()


OTRAS_PROCESADORAS = (("NARANJA", "Naranja"), ("AMEX", "American Express"), ("AMERICAN", "American Express"),
                      ("CABAL", "Cabal"))


def marca_otra_procesadora(detalle):
    """Tarjetas que pasan por el gateway Decidir pero no las liquida Payway (cada procesadora liquida la suya)."""
    t = (detalle or "").upper()
    for clave, nombre in OTRAS_PROCESADORAS:
        if clave in t:
            return nombre
    return None


CANALES = ["Sitios PLUSMAR", "Canales UNIBUS", "Agencias y otros", "Sin canal"]


def canal_de(entro_por):
    """Canal de venta según unibus.agencias.entroPor.
    Sitios PLUSMAR: shop/app/mobile de Plusmar, Cóndor Estrella y Jetmar (s_plus, app_plus, m_plus, s_cond, m_cond, s_jetm...).
    Canales UNIBUS: Shop/Mobile Unibus (s_ubus, m_ubus), Unibus App (UAP), Unibot (ubot) y Ticket Online (s_tol, m_tol).
    v22: Ticket Online pasa a Canales UNIBUS (pedido de Ailen, 03/11/2026).
    Agencias y otros: el resto (Sabre, Terminal de Micros, agencias, etc.)."""
    e = (entro_por or "").strip().lower()
    if not e:
        return "Sin canal"
    suf = e.split("_")[-1]
    if suf in ("plus", "cond", "jetm"):
        return "Sitios PLUSMAR"
    if suf in ("ubus", "tol") or e in ("uap", "ubot", "unibot"):
        return "Canales UNIBUS"
    return "Agencias y otros"


def marca_por_bin(nro_tarj):
    """v47: marca de otra procesadora reconocida por el BIN (para MODO, que no informa la marca en detallePago)."""
    t = "".join(ch for ch in str(nro_tarj or "") if ch.isdigit())
    if t[:2] in config.AMEX_PREFIJOS:
        return "American Express"
    if t[:6] in config.CABAL_BINES:
        return "Cabal"
    if t[:6] in config.NARANJA_BINES:   # v51
        return "Naranja"
    return None


def _medio(comercio, forma, detalle=None, nro_tarj=None):
    base = f"{comercio or 'Sin comercio'} · {forma or 'Sin forma de pago'}"
    if forma and "DECIDIR" in forma.upper():
        marca = marca_otra_procesadora(detalle)
        if marca:
            return f"{base} · {marca}"
    if forma and "MODO" in forma.upper():   # v47
        marca = marca_por_bin(nro_tarj)
        if marca:
            return f"{base} · {marca}"
    return base


def normalizar_venta(raw: dict) -> dict:
    f = {}
    for c in db.VENTAS_COLS:
        v = _norm_valor(c, raw.get(c))
        if c in db.VENTAS_NUM and v is not None:
            try:
                v = float(v)
            except (TypeError, ValueError):
                v = None
        elif v is not None and not isinstance(v, str):
            v = str(v)
        f[c] = v
    f["fecha_base"] = f["fechaVenta"][:10] if f.get("fechaVenta") else None
    f["medio"] = _medio(f.get("comercio"), f.get("formaPago"), f.get("detallePago"), f.get("NroTarj"))
    f["canal"] = canal_de(f.get("entroPor"))
    return f


def cargar_stage_ventas(con, filas_raw):
    cols = db.VENTAS_COLS + ["fecha_base", "medio", "cargado_en", "canal"]
    ahora = _ahora()
    datos = []
    for raw in filas_raw:
        f = normalizar_venta(raw)
        if f.get("idUnicoAmph") and f.get("fecha_base"):
            datos.append([f.get(c) for c in db.VENTAS_COLS] + [f["fecha_base"], f["medio"], ahora, f["canal"]])
    con.executemany(f"INSERT INTO ventas_plusmar_stage ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", datos)
    return len(datos)


def aplicar_ventas(con, desde: str, hasta: str):
    """Reemplaza la ventana con lo cargado en stage y actualiza medios y transportistas detectados."""
    ahora = _ahora()
    con.execute("DELETE FROM ventas_plusmar_todo WHERE fecha_base BETWEEN ? AND ?", (desde, hasta))
    con.execute("INSERT OR REPLACE INTO ventas_plusmar_todo SELECT * FROM ventas_plusmar_stage WHERE fecha_base BETWEEN ? AND ?",
                (desde, hasta))
    n = con.execute("SELECT COUNT(*) FROM ventas_plusmar_todo WHERE fecha_base BETWEEN ? AND ?", (desde, hasta)).fetchone()[0]
    for r in con.execute("SELECT medio, MAX(comercio) comercio, MAX(formaPago) forma, MIN(fecha_base) f FROM ventas_plusmar_stage GROUP BY medio").fetchall():
        conc = 1 if ((r["comercio"] or "").upper() == config.COMERCIO_VENTAS.upper()
                     and not marca_otra_procesadora(r["medio"].split(" · ")[-1] if r["medio"].count(" · ") >= 2 else "")) else 0
        con.execute("""INSERT OR IGNORE INTO medios_venta (medio, comercio, formaPago, conciliado, primera_vez, actualizado_en, actualizado_por)
                       VALUES (?,?,?,?,?,?,?)""", (r["medio"], r["comercio"], r["forma"], conc, r["f"], ahora, "automatico"))
    for r in con.execute("SELECT idTransportista t, MIN(fecha_base) mn, MAX(fecha_base) mx FROM ventas_plusmar_stage WHERE idTransportista IS NOT NULL GROUP BY 1").fetchall():
        con.execute("""INSERT INTO transportistas_plusmar (idTransportista, primera_vez, ultima_vez) VALUES (?,?,?)
                       ON CONFLICT(idTransportista) DO UPDATE SET primera_vez = MIN(primera_vez, excluded.primera_vez),
                       ultima_vez = MAX(ultima_vez, excluded.ultima_vez)""", (int(r["t"]), r["mn"], r["mx"]))
    con.execute("DELETE FROM ventas_plusmar_stage")
    recalcular_medios(con, desde, hasta)
    return n


def recalcular_medios(con, desde: str, hasta: str):
    """Marca automática de cada medio según cuánto de su venta aparece de verdad en la conciliación
    (se excluyen los últimos 3 días, que Payway todavía no presentó). Las marcas puestas a mano por el
    Admin no se tocan."""
    # siempre sobre los últimos 180 días guardados (aunque la carga sea la rápida de 7 días)
    desde = (dt.date.today() - dt.timedelta(days=config.VENTANA_DIAS)).isoformat()
    corte = (dt.date.today() - dt.timedelta(days=3)).isoformat()
    ahora = _ahora()
    filas = con.execute("""
        SELECT v.medio, COUNT(*) n,
               SUM(CASE WHEN EXISTS (SELECT 1 FROM conciliacion_todo c WHERE c.orderIdgral = v.orderIdgral AND c.Boletos = v.boleto)
                        THEN 1 ELSE 0 END) en_conc
        FROM ventas_plusmar_todo v WHERE v.fecha_base BETWEEN ? AND ? GROUP BY v.medio""", (desde, corte)).fetchall()
    for r in filas:
        cob = round(100.0 * (r["en_conc"] or 0) / r["n"], 1) if r["n"] else None
        con.execute("UPDATE medios_venta SET cobertura=? WHERE medio=?", (cob, r["medio"]))
        if cob is not None:
            con.execute("""UPDATE medios_venta SET conciliado=?, actualizado_en=?
                           WHERE medio=? AND IFNULL(actualizado_por,'automatico')='automatico'""",
                        (1 if cob >= 50 else 0, ahora, r["medio"]))


def sincronizar_ventas(desde: dt.date, hasta: dt.date, csv_path=None):
    with db.conexion() as con:
        con.execute("DELETE FROM ventas_plusmar_stage")
    total = 0
    if csv_path:
        with open(csv_path, encoding="utf-8-sig", newline="") as fh:
            filas = list(csv.DictReader(fh))
        with db.conexion() as con:
            total += cargar_stage_ventas(con, filas)
    else:
        for a, b in tramos(desde, hasta, config.TRAMO_DIAS):
            filas = traer_ventas_tramo(a, b)
            with db.conexion() as con:
                total += cargar_stage_ventas(con, filas)
            del filas
    with db.conexion() as con:
        return aplicar_ventas(con, desde.isoformat(), hasta.isoformat())


# ------------------------------------------------------------------ contracargos (sp_contracargos_plusmar)
CC_COLS = ["id_Presentadas", "fecha_pres", "fecha_compra", "fecha_pago", "importe", "establecimiento", "estado", "api_status",
           "tid", "autorizacion", "nro_comprobante", "nro_lote", "cant_cuotas", "tarjeta", "orderIdgral"]


def traer_contracargos(desde: dt.date, hasta: dt.date):
    import pymysql
    con = pymysql.connect(host=config.DB_HOST, port=config.DB_PORT, user=config.DB_USER, password=config.DB_PASS,
                          database=config.DB_NAME, charset="utf8mb4", cursorclass=pymysql.cursors.DictCursor,
                          connect_timeout=20, read_timeout=600)
    try:
        with con.cursor() as cur:
            cur.callproc(config.SP_CONTRACARGOS, (desde.isoformat(), hasta.isoformat()))
            filas = list(cur.fetchall())
            while cur.nextset():
                pass
        return filas
    finally:
        con.close()


def _cc_norm(raw):
    f = {}
    for c in CC_COLS:
        v = raw.get(c)
        if isinstance(v, decimal.Decimal):
            v = float(v)
        elif isinstance(v, dt.datetime):
            v = v.strftime("%Y-%m-%d %H:%M:%S")
        elif isinstance(v, dt.date):
            v = v.strftime("%Y-%m-%d")
        if isinstance(v, str):
            v = v.strip() or None
            if v and v.endswith(".0") and len(v) == 21:
                v = v[:-2]
        f[c] = v
    f["importe"] = float(f["importe"]) if f.get("importe") not in (None, "") else None
    f["id_Presentadas"] = int(float(f["id_Presentadas"]))
    return f


def resolver_contracargo(con, f):
    """Busca la venta original: por número de orden, por TID o por tarjeta + autorización + importe."""
    if f.get("orderIdgral"):
        r = con.execute("SELECT orderIdgral, localizador FROM conciliacion_todo WHERE orderIdgral=? LIMIT 1", (f["orderIdgral"],)).fetchone()
        return f["orderIdgral"], (r["localizador"] if r else None), "orden"
    if f.get("tid"):
        r = con.execute("SELECT orderIdgral, localizador FROM conciliacion_todo WHERE tidVenta=? LIMIT 1", (f["tid"],)).fetchone() \
            or con.execute("SELECT orderIdgral, localizador FROM ventas_plusmar_todo WHERE tid=? LIMIT 1", (f["tid"],)).fetchone()
        if r:
            return r["orderIdgral"], r["localizador"], "tid"
    if not f.get("tarjeta"):
        return None, None, "sin_cruce"
    ult4 = f["tarjeta"][-4:]
    imp = abs(f["importe"] or 0)
    aut = (f.get("autorizacion") or "").lstrip("0")
    if aut:  # Payway informa muchos contracargos con autorización 00000: en ese caso no sirve para cruzar
        r = con.execute("""SELECT orderIdgral, localizador FROM conciliacion_todo
                           WHERE tarjeta_ult4=? AND LTRIM(autorizacion_payway,'0')=? AND ABS(ABS(IFNULL(importe_payway,0)) - ?) <= 1
                           LIMIT 1""", (ult4, aut, imp)).fetchone() \
            or con.execute("""SELECT orderIdgral, localizador FROM conciliacion_todo
                              WHERE tarjeta_ult4=? AND LTRIM(autTarj,'0')=? LIMIT 1""", (ult4, aut)).fetchone()
        if r:
            return r["orderIdgral"], r["localizador"], "tarjeta"
    fc = (f.get("fecha_compra") or "")[:10]
    if fc:
        # misma tarjeta, fecha ±3 días e importe ±$1 (por boleto o total de la orden): solo si hay una única orden
        ords = con.execute("""SELECT orderIdgral, MAX(localizador) localizador FROM conciliacion_todo
                              WHERE tarjeta_ult4=? AND ABS(julianday(fecha_base) - julianday(?)) <= 3
                              GROUP BY orderIdgral
                              HAVING ABS(SUM(ABS(IFNULL(importeCobrado,0))) - ?) <= 1 OR ABS(MAX(ABS(IFNULL(importe_payway,0))) - ?) <= 1
                                  OR SUM(CASE WHEN ABS(ABS(IFNULL(importeCobrado,0)) - ?) <= 1 THEN 1 ELSE 0 END) > 0""",
                           (ult4, fc, imp, imp, imp)).fetchall()
        if len(ords) == 1:
            return ords[0]["orderIdgral"], ords[0]["localizador"], "tarjeta_importe"
        ords = con.execute("""SELECT orderIdgral, MAX(localizador) localizador FROM conciliacion_todo
                              WHERE tarjeta_ult4=? AND ABS(julianday(fecha_base) - julianday(?)) <= 3 GROUP BY orderIdgral""",
                           (ult4, fc)).fetchall()
        if len(ords) == 1:
            return ords[0]["orderIdgral"], ords[0]["localizador"], "tarjeta_fecha"
    return None, None, "sin_cruce"


def sincronizar_contracargos(desde: dt.date, hasta: dt.date, csv_path=None):
    if csv_path:
        with open(csv_path, encoding="utf-8-sig", newline="") as fh:
            crudo = list(csv.DictReader(fh))
    else:
        crudo = traer_contracargos(desde, hasta)
    ahora = _ahora()
    with db.conexion() as con:
        previas = {r[0]: r[1] for r in con.execute("SELECT id_Presentadas, primera_vez FROM contracargos")}
        filas = []
        for raw in crudo:
            f = _cc_norm(raw)
            orden, loc, cruce = resolver_contracargo(con, f)
            filas.append([f.get(c) for c in CC_COLS] + [orden, loc, cruce, previas.get(f["id_Presentadas"], ahora), ahora])
        con.execute("DELETE FROM contracargos WHERE substr(fecha_pres,1,10) BETWEEN ? AND ?", (desde.isoformat(), hasta.isoformat()))
        cols = CC_COLS + ["orden_resuelta", "localizador", "cruce", "primera_vez", "cargado_en"]
        con.executemany(f"INSERT OR REPLACE INTO contracargos ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", filas)
    return len(filas)


# ---------------------------------------------------------------- v28: desglose impositivo de liquidaciones
def traer_desglose(desde: dt.date, hasta: dt.date, sp=None):
    """sp_liquidaciones_payway (una fila por liquidación) o, con sp, sp_liquidaciones_payway_detalle (v29)."""
    import pymysql
    con = pymysql.connect(host=config.DB_HOST, port=config.DB_PORT, user=config.DB_USER, password=config.DB_PASS,
                          database=config.DB_NAME, charset="utf8mb4", cursorclass=pymysql.cursors.DictCursor,
                          connect_timeout=20, read_timeout=600)
    try:
        with con.cursor() as cur:
            cur.callproc(sp or config.SP_LIQUIDACIONES, (desde.isoformat(), hasta.isoformat(), config.ESTABLECIMIENTOS))
            filas = list(cur.fetchall())
            while cur.nextset():
                pass
        return filas
    finally:
        con.close()


_DESG_TEXTO = {"nro_comercio", "nro_liq", "fecha_presentacion", "fecha_pago", "tipoliq", "moneda", "jurisdiccion_iibb_1",
               "alicuota_iibb_sirtac", "plan", "codigo_iva_cf"}


def _desg_valor(c, v):
    if v is None or v == "":
        return None
    if c in _DESG_TEXTO:
        if isinstance(v, (dt.datetime, dt.date)):
            return v.isoformat()[:10]
        return str(v).strip()
    try:
        return float(str(v).replace(",", ".")) if not isinstance(v, (int, float, decimal.Decimal)) else float(v)
    except ValueError:
        return None


def sincronizar_desglose_detalle(desde: dt.date, hasta: dt.date, csv_path=None):
    """v29: reemplaza el detalle por operación con fecha de pago en [desde, hasta]. Si el SP falla, no se borra nada."""
    if csv_path:
        with open(csv_path, encoding="utf-8-sig", newline="") as fh:
            crudo = list(csv.DictReader(fh))
    else:
        crudo = traer_desglose(desde, hasta, config.SP_LIQUIDACIONES_DETALLE)
    ahora = _ahora()
    d_iso, h_iso = desde.isoformat(), hasta.isoformat()
    i_pago = db.DESGLOSE_DET_COLS.index("fecha_pago")
    filas = [[_desg_valor(c, raw.get(c)) for c in db.DESGLOSE_DET_COLS] + [ahora] for raw in crudo]
    filas = [f for f in filas if f[i_pago] and d_iso <= f[i_pago] <= h_iso]
    cols = db.DESGLOSE_DET_COLS + ["actualizado_en"]
    with db.conexion() as con:
        con.execute("DELETE FROM liquidaciones_payway_det WHERE fecha_pago BETWEEN ? AND ?", (d_iso, h_iso))
        con.executemany(f"INSERT INTO liquidaciones_payway_det ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", filas)
    return len(filas)


def sincronizar_desglose(desde: dt.date, hasta: dt.date, csv_path=None):
    """Reemplaza las liquidaciones con fecha de pago en [desde, hasta]. Si el SP falla, no se borra nada."""
    if csv_path:
        with open(csv_path, encoding="utf-8-sig", newline="") as fh:
            crudo = list(csv.DictReader(fh))
    else:
        crudo = traer_desglose(desde, hasta)
    ahora = _ahora()
    d_iso, h_iso = desde.isoformat(), hasta.isoformat()
    filas = [[_desg_valor(c, raw.get(c)) for c in db.DESGLOSE_COLS] + [ahora] for raw in crudo]
    # solo lo que cae en la ventana que se borra: así una recarga nunca duplica
    i_pago = db.DESGLOSE_COLS.index("fecha_pago")
    filas = [f for f in filas if f[i_pago] and d_iso <= f[i_pago] <= h_iso]
    cols = db.DESGLOSE_COLS + ["actualizado_en"]
    with db.conexion() as con:
        con.execute("DELETE FROM liquidaciones_payway WHERE fecha_pago BETWEEN ? AND ?", (d_iso, h_iso))
        con.executemany(f"INSERT INTO liquidaciones_payway ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", filas)
    return len(filas)


def tramos(desde: dt.date, hasta: dt.date, dias: int):
    ini = desde
    while ini <= hasta:
        fin = min(ini + dt.timedelta(days=dias - 1), hasta)
        yield ini, fin
        ini = fin + dt.timedelta(days=1)


def respaldar_base(dias=7):
    """Copia consistente de la SQLite en data/backups (una por dia, guarda las ultimas `dias`)."""
    import sqlite3
    if not config.SQLITE_PATH.exists():
        return
    carpeta = config.SQLITE_PATH.parent / "backups"
    carpeta.mkdir(exist_ok=True)
    destino = carpeta / f"conciliador-{dt.date.today().isoformat()}.db"
    src = sqlite3.connect(str(config.SQLITE_PATH))
    dst = sqlite3.connect(str(destino))
    with dst:
        src.backup(dst)
    src.close(); dst.close()
    for viejo in sorted(carpeta.glob("conciliador-*.db"))[:-dias]:
        viejo.unlink()


def ejecutar(desde=None, hasta=None, disparada_por="cron", csv_path=None, csv_ventas=None, modo="completa", csv_contracargos=None,
             csv_desglose=None, csv_desglose_det=None):
    # v27: la sincronización escribe las tablas completas: nunca con el filtro de comercio de un pedido web
    with db.sin_comercio():
        return _ejecutar(desde, hasta, disparada_por, csv_path, csv_ventas, modo, csv_contracargos, csv_desglose, csv_desglose_det)


def _ejecutar(desde, hasta, disparada_por, csv_path, csv_ventas, modo, csv_contracargos, csv_desglose=None, csv_desglose_det=None):
    db.init_db()
    config.LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
    lock = open(config.LOCK_FILE, "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return {"estado": "ocupado", "mensaje": "Ya hay una sincronizacion en curso"}

    if modo != "rapida":
        respaldar_base()
    hoy = dt.date.today()
    hasta = hasta or hoy
    if modo == "rapida" and not desde:
        desde = hoy - dt.timedelta(days=config.RAPIDA_DIAS)
    desde = desde or (hoy - dt.timedelta(days=config.VENTANA_DIAS))
    t0 = time.time()
    with db.conexion() as con:
        cur = con.execute("INSERT INTO corridas (inicio, desde, hasta, estado, disparada_por, modo) VALUES (?,?,?,?,?,?)",
                          (_ahora(), desde.isoformat(), hasta.isoformat(), "en_curso", disparada_por, modo))
        corrida_id = cur.lastrowid
    try:
        n_tramos = 0
        d_iso, h_iso = desde.isoformat(), hasta.isoformat()
        with db.conexion() as con:
            con.execute("DELETE FROM conciliacion_stage")
        if csv_path:
            with open(csv_path, encoding="utf-8-sig", newline="") as fh, db.conexion() as con:
                acumular_stage(con, csv.DictReader(fh), d_iso, h_iso)
            n_tramos = 1
        else:
            for a, b in tramos(desde, hasta, config.TRAMO_DIAS):
                crudo = traer_tramo(a, b)
                with db.conexion() as con:
                    acumular_stage(con, crudo, d_iso, h_iso)   # el tramo va a disco y se libera
                del crudo
                gc.collect()
                n_tramos += 1
        with db.conexion() as con:
            res = procesar_stage(con, d_iso, h_iso, corrida_id)
            con.execute("UPDATE corridas SET fin=?, estado=?, filas=?, tramos=?, cambios=?, liquidaciones=?, "
                        "liq_sin_cierre=?, segundos=?, mensaje=? WHERE id=?",
                        (_ahora(), "ok", res["filas"], n_tramos, res["cambios"], res["liquidaciones"],
                         res["liq_sin_cierre"], round(time.time() - t0, 1), None, corrida_id))
        gc.collect()
        # venta completa: si falla no afecta la conciliación, queda anotado en la corrida (v27: solo si la instancia la usa)
        n_ventas, msg_v = None, None
        if config.MOD_VENTAS:
            try:
                n_ventas = sincronizar_ventas(desde, hasta, csv_ventas)
            except Exception as e:  # noqa: BLE001
                n_ventas, msg_v = None, f"Venta {config.EMPRESA_NOMBRE}: {str(e)[:400]}"
        with db.conexion() as con:
            con.execute("UPDATE corridas SET ventas=?, mensaje_ventas=? WHERE id=?", (n_ventas, msg_v, corrida_id))
        # contracargos de Payway: si falla no afecta lo demás (v27: solo si la instancia los usa)
        n_cc, msg_cc = None, None
        if config.MOD_CONTRACARGOS:
            try:
                n_cc = sincronizar_contracargos(desde, hasta, csv_contracargos)
            except Exception as e:  # noqa: BLE001
                n_cc, msg_cc = None, f"Valores en revisión: {str(e)[:300]}"
        if msg_cc:
            with db.conexion() as con:
                con.execute("UPDATE corridas SET mensaje_ventas = TRIM(IFNULL(mensaje_ventas,'') || ' ' || ?) WHERE id=?", (msg_cc, corrida_id))
        if config.MOD_VENTAS:
            try:
                from .extras import avisar_transportistas_pendientes
                avisar_transportistas_pendientes()
            except Exception:  # noqa: BLE001  (el aviso nunca frena la sincronización)
                pass
        # v28: desglose impositivo de las liquidaciones; si falla no afecta la conciliación, queda anotado en la corrida
        n_dg, msg_dg = None, None
        if config.MOD_DESGLOSE:
            try:
                n_dg = sincronizar_desglose(desde, hasta, csv_desglose)
            except Exception as e:  # noqa: BLE001
                n_dg, msg_dg = None, f"Desglose de liquidaciones: {str(e)[:300]}"
            try:  # v29: detalle por operación (si falla, el desglose sigue con los totales)
                sincronizar_desglose_detalle(desde, hasta, csv_desglose_det)
            except Exception as e:  # noqa: BLE001
                msg_dg = ((msg_dg + " ") if msg_dg else "") + f"Detalle por operación: {str(e)[:300]}"
        if msg_dg:
            with db.conexion() as con:
                con.execute("UPDATE corridas SET mensaje_ventas = TRIM(IFNULL(mensaje_ventas,'') || ' ' || ?) WHERE id=?", (msg_dg, corrida_id))
        res.update({"estado": "ok", "corrida_id": corrida_id, "tramos": n_tramos, "ventas": n_ventas, "error_ventas": msg_v,
                    "contracargos": n_cc, "error_contracargos": msg_cc})
        if config.MOD_DESGLOSE:
            res.update({"liquidaciones_desglose": n_dg, "error_desglose": msg_dg})
        return res
    except Exception as e:  # se registra el error y se re-lanza para que systemd lo marque como fallido
        with db.conexion() as con:
            con.execute("UPDATE corridas SET fin=?, estado=?, segundos=?, mensaje=? WHERE id=?",
                        (_ahora(), "error", round(time.time() - t0, 1), str(e)[:900], corrida_id))
        raise
    finally:
        fcntl.flock(lock, fcntl.LOCK_UN)
        lock.close()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--desde")
    p.add_argument("--hasta")
    p.add_argument("--csv")
    p.add_argument("--csv-ventas")
    p.add_argument("--csv-desglose")
    p.add_argument("--csv-desglose-det")
    p.add_argument("--rapida", action="store_true", help=f"solo los últimos {config.RAPIDA_DIAS} días")
    a = p.parse_args()
    d = dt.date.fromisoformat(a.desde) if a.desde else None
    h = dt.date.fromisoformat(a.hasta) if a.hasta else None
    res = ejecutar(d, h, "manual" if (a.desde or a.csv) else "cron", a.csv, a.csv_ventas,
                   "rapida" if a.rapida else "completa", csv_desglose=a.csv_desglose,
                   csv_desglose_det=a.csv_desglose_det)
    print(res)
    sys.exit(0 if res.get("estado") in ("ok", "ocupado") else 1)


if __name__ == "__main__":
    main()
