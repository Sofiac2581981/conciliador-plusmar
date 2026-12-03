"""Venta completa de PLUSMAR: módulo Resto de la venta y módulo Control."""
import csv
import io
from datetime import date, datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from . import config, db, security
from .main_deps import auditar, ip_de, requiere, usuario_actual

router = APIRouter()

TABLA_COLS = ["fechaVenta", "estadoTicket", "canal", "entroPorDescripcion", "medio", "formaPago", "comercio", "detallePago", "localizador", "orderIdgral",
              "boleto", "idTransportista", "denOrigen", "denDestino", "fechaServicio", "importeOrig", "importeDescuento",
              "importeServiceCharge", "importeRecargoTc", "importeCobrado", "NroTarj", "autTarj", "idUnicoAmph"]
EXPORT_COLS = ["idUnicoAmph", "idVenta", "idTicket", "fechaVenta", "estadoTicket", "formaPago", "detallePago", "comercio",
               "medio", "canal", "entroPor", "entroPorDescripcion", "localizador", "orderIdgral", "boleto", "idTransportista", "NroTarj", "autTarj", "cuponTarj", "tid",
               "moneda", "idAgencia", "clasificacion", "devuelto", "anulado", "contracargo", "importeTarj",
               "importeCobrado", "importeOrig", "importeDescuento", "importeRecargoTc", "importeImpuestos",
               "importeServiceCharge", "importePercepAfip", "denOrigen", "denDestino", "fechaServicio", "butaca",
               "calidad", "servicio", "internacional"]


def _rango(desde, hasta, dias=29):
    h = date.fromisoformat(hasta) if hasta else date.today()
    d = date.fromisoformat(desde) if desde else h - timedelta(days=dias)
    if d > h:
        raise HTTPException(400, "Rango de fechas inválido")
    return d.isoformat(), h.isoformat()


def _rows(con, sql, p=()):
    return [dict(r) for r in con.execute(sql, p).fetchall()]


def _filtro(desde, hasta, alcance="resto", medio=None, estado=None, q=None, canal=None):
    d, h = _rango(desde, hasta)
    w = ["v.fecha_base BETWEEN ? AND ?"]
    p = [d, h]
    if canal:
        w.append("IFNULL(v.canal, 'Sin canal') = ?"); p.append(canal)
    if alcance == "resto":
        w.append("IFNULL(m.conciliado, 0) = 0")
    elif alcance == "conciliado":
        w.append("m.conciliado = 1")
    if medio:
        w.append("v.medio = ?"); p.append(medio)
    if estado:
        w.append("v.estadoTicket = ?"); p.append(estado)
    if q:
        q = q.strip()[:60]
        w.append("(v.localizador LIKE ? OR v.orderIdgral LIKE ? OR v.boleto LIKE ? OR v.autTarj LIKE ?)")
        p.extend([f"%{q}%"] * 4)
    return " AND ".join(w), p, d, h


BASE = ("FROM ventas_plusmar v JOIN transportistas_plusmar tp ON tp.idTransportista = v.idTransportista AND tp.estado = 'aprobado' "
        "LEFT JOIN medios_venta m ON m.medio = v.medio")


@router.get("/api/resto")
def resto(desde: Optional[str] = None, hasta: Optional[str] = None, alcance: str = "resto", medio: Optional[str] = None,
          estado: Optional[str] = None, q: Optional[str] = None, pagina: int = 1, por_pagina: int = 50,
          canal: Optional[str] = None, u: dict = Depends(usuario_actual)):
    if alcance not in ("resto", "todo", "conciliado"):
        alcance = "resto"
    por_pagina = max(10, min(por_pagina, 200)); pagina = max(1, pagina)
    w, p, d, h = _filtro(desde, hasta, alcance, medio, estado, q, canal)
    wt, pt, _, _ = _filtro(desde, hasta, "todo", canal=canal)
    wc, pc, _, _ = _filtro(desde, hasta, "todo")
    with db.conexion() as con:
        tot = dict(con.execute(f"""SELECT COUNT(*) boletos, ROUND(SUM(IFNULL(v.importeCobrado,0)),2) importe,
                ROUND(SUM(CASE WHEN m.conciliado=1 THEN IFNULL(v.importeCobrado,0) END),2) conciliado,
                SUM(CASE WHEN m.conciliado=1 THEN 1 ELSE 0 END) boletos_conciliado,
                ROUND(SUM(CASE WHEN IFNULL(m.conciliado,0)=0 THEN IFNULL(v.importeCobrado,0) END),2) resto,
                SUM(CASE WHEN IFNULL(m.conciliado,0)=0 THEN 1 ELSE 0 END) boletos_resto,
                COUNT(DISTINCT v.orderIdgral) ordenes {BASE} WHERE {wt}""", pt).fetchone())
        por_medio = _rows(con, f"""SELECT v.medio, IFNULL(m.conciliado,0) conciliado, IFNULL(m.visible,1) visible, COUNT(*) boletos,
                ROUND(SUM(IFNULL(v.importeCobrado,0)),2) importe {BASE} WHERE {wt} GROUP BY v.medio ORDER BY importe DESC""", pt)
        por_estado = _rows(con, f"""SELECT v.estadoTicket estado, COUNT(*) boletos, ROUND(SUM(IFNULL(v.importeCobrado,0)),2) importe
                {BASE} WHERE {w} GROUP BY 1 ORDER BY 2 DESC""", p)
        diario = _rows(con, f"""SELECT v.fecha_base fecha, ROUND(SUM(CASE WHEN m.conciliado=1 THEN v.importeCobrado ELSE 0 END),2) conciliado,
                ROUND(SUM(CASE WHEN IFNULL(m.conciliado,0)=0 THEN v.importeCobrado ELSE 0 END),2) resto
                {BASE} WHERE {wt} GROUP BY 1 ORDER BY 1""", pt)
        por_canal = _rows(con, f"""SELECT IFNULL(v.canal, 'Sin canal') canal, COUNT(*) boletos, ROUND(SUM(IFNULL(v.importeCobrado,0)),2) importe,
                ROUND(SUM(CASE WHEN m.conciliado=1 THEN IFNULL(v.importeCobrado,0) END),2) conciliado
                {BASE} WHERE {wc} GROUP BY 1 ORDER BY importe DESC""", pc)
        total = con.execute(f"SELECT COUNT(*) {BASE} WHERE {w}", p).fetchone()[0]
        filas = _rows(con, f"""SELECT {",".join('v.' + c for c in TABLA_COLS)} {BASE} WHERE {w}
                ORDER BY v.fechaVenta DESC, v.orderIdgral, v.boleto LIMIT ? OFFSET ?""", p + [por_pagina, (pagina - 1) * por_pagina])
        ult = con.execute("SELECT MAX(cargado_en) FROM ventas_plusmar").fetchone()[0]
    vt = tot["importe"] or 0
    tot["pct_resto"] = round((tot["resto"] or 0) / vt * 100, 2) if vt else None
    return {"desde": d, "hasta": h, "alcance": alcance, "canal": canal, "totales": tot, "por_medio": por_medio, "por_estado": por_estado,
            "por_canal": por_canal, "diario": diario, "total": total, "pagina": pagina, "por_pagina": por_pagina, "filas": filas, "cargado_en": ult}


@router.get("/api/resto.csv")
def resto_csv(req: Request, desde: Optional[str] = None, hasta: Optional[str] = None, alcance: str = "resto",
              medio: Optional[str] = None, estado: Optional[str] = None, q: Optional[str] = None,
              canal: Optional[str] = None, u: dict = Depends(requiere("admin", "supervisor"))):
    if alcance not in ("resto", "todo", "conciliado"):
        alcance = "resto"
    w, p, d, h = _filtro(desde, hasta, alcance, medio, estado, q, canal)
    with db.conexion() as con:
        filas = con.execute(f"""SELECT {",".join('v.' + c for c in EXPORT_COLS)}, CASE WHEN m.conciliado=1 THEN 'Conciliado' ELSE 'Resto' END
                {BASE} WHERE {w} ORDER BY v.fechaVenta, v.orderIdgral, v.boleto LIMIT 300000""", p).fetchall()
    buf = io.StringIO()
    wr = csv.writer(buf, delimiter=";")
    wr.writerow([("valor_en_revision" if c == "contracargo" else c) for c in EXPORT_COLS] + ["alcance"])
    for r in filas:
        wr.writerow([security.celda_csv(v) for v in r])
    auditar(u["usuario"], ip_de(req), "exportar_venta", f"{alcance} {d}..{h} filas={len(filas)}")
    return StreamingResponse(iter(["\ufeff" + buf.getvalue()]), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="venta_plusmar_{alcance}_{d}_{h}.csv"'})


class MedioIn(BaseModel):
    medio: str
    conciliado: bool


@router.get("/api/medios")
def medios(u: dict = Depends(usuario_actual)):
    with db.conexion() as con:
        return _rows(con, """SELECT * FROM (SELECT m.*, (SELECT COUNT(*) FROM ventas_plusmar v WHERE v.medio = m.medio) boletos,
                (SELECT MAX(fecha_base) FROM ventas_plusmar v WHERE v.medio = m.medio) ultima_venta
                FROM medios_venta m) x WHERE boletos > 0 ORDER BY conciliado DESC, boletos DESC""")


@router.put("/api/medios")
def guardar_medio(body: MedioIn, req: Request, u: dict = Depends(requiere("admin"))):
    with db.conexion() as con:
        n = con.execute("UPDATE medios_venta SET conciliado=?, actualizado_en=?, actualizado_por=? WHERE medio=?",
                        (1 if body.conciliado else 0, datetime.now().strftime("%Y-%m-%d %H:%M:%S"), u["usuario"], body.medio)).rowcount
    if not n:
        raise HTTPException(404, "Medio inexistente")
    auditar(u["usuario"], ip_de(req), "medio_conciliado", f"{body.medio}={body.conciliado}")
    return {"ok": True}


# ------------------------------------------------------------------ control
def calcular_control(d: str, h: str):
    with db.conexion() as con:
        # 1. Boletos de medios conciliados que no figuran en la conciliación (por orden + boleto)
        fuera = _rows(con, """SELECT v.fecha_base, v.orderIdgral, v.localizador, v.boleto, v.estadoTicket, v.medio, v.importeCobrado
            FROM ventas_plusmar v JOIN medios_venta m ON m.medio = v.medio AND m.conciliado = 1
            JOIN transportistas_plusmar tp ON tp.idTransportista = v.idTransportista AND tp.estado = 'aprobado'
            WHERE v.fecha_base BETWEEN ? AND ?
              AND NOT EXISTS (SELECT 1 FROM conciliacion c WHERE c.orderIdgral = v.orderIdgral AND c.Boletos = v.boleto)
            ORDER BY v.fecha_base, v.orderIdgral LIMIT 2000""", (d, h))
        # 2. Boletos de la conciliación que no figuran en la venta de PLUSMAR
        sin_venta = _rows(con, """SELECT c.fecha_base, c.orderIdgral, c.localizador, c.Boletos boleto, c.tipo_operacion,
                c.estado_conciliacion, c.importeCobrado
            FROM conciliacion c
            WHERE c.fecha_base BETWEEN ? AND ? AND c.Boletos IS NOT NULL
              AND NOT EXISTS (SELECT 1 FROM ventas_plusmar v WHERE v.orderIdgral = c.orderIdgral AND v.boleto = c.Boletos)
            ORDER BY c.fecha_base, c.orderIdgral LIMIT 2000""", (d, h))
        # 3. Días sin venta cargada dentro del rango con datos
        dias = _rows(con, """SELECT fecha_base fecha, COUNT(*) boletos, ROUND(SUM(importeCobrado),2) importe,
                SUM(CASE WHEN m.conciliado=1 THEN 1 ELSE 0 END) boletos_conciliado
                FROM ventas_plusmar v LEFT JOIN medios_venta m ON m.medio = v.medio
                JOIN transportistas_plusmar tp ON tp.idTransportista = v.idTransportista AND tp.estado = 'aprobado'
                WHERE fecha_base BETWEEN ? AND ? GROUP BY 1 ORDER BY 1""", (d, h))
        transp = _rows(con, """SELECT t.*, (SELECT COUNT(*) FROM ventas_plusmar v WHERE v.idTransportista = t.idTransportista) boletos,
                (SELECT ROUND(SUM(importeCobrado),2) FROM ventas_plusmar v WHERE v.idTransportista = t.idTransportista) importe,
                (SELECT GROUP_CONCAT(DISTINCT SUBSTR(idUnicoAmph,1,3)) FROM ventas_plusmar v WHERE v.idTransportista = t.idTransportista) prefijos,
                (SELECT denOrigen || ' → ' || denDestino FROM ventas_plusmar v WHERE v.idTransportista = t.idTransportista LIMIT 1) ejemplo
                FROM transportistas_plusmar t ORDER BY CASE t.estado WHEN 'pendiente' THEN 0 ELSE 1 END, t.primera_vez DESC""")
        medios_nuevos = _rows(con, "SELECT * FROM medios_venta WHERE primera_vez >= ? ORDER BY primera_vez DESC",
                              ((date.today() - timedelta(days=30)).isoformat(),))
        ult = con.execute("SELECT id, fin, estado, ventas, mensaje_ventas FROM corridas ORDER BY id DESC LIMIT 1").fetchone()
    fechas = {x["fecha"] for x in dias}
    faltan = []
    if dias:
        x = date.fromisoformat(min(fechas))
        while x <= min(date.fromisoformat(h), date.today() - timedelta(days=1)):
            if x.isoformat() not in fechas:
                faltan.append(x.isoformat())
            x += timedelta(days=1)
    pendientes = [t for t in transp if t["estado"] == "pendiente"]
    chequeos = [
        {"id": "fuera", "titulo": "Venta con tarjeta fuera de la conciliación", "cantidad": len(fuera),
         "importe": round(sum(x["importeCobrado"] or 0 for x in fuera), 2), "nivel": "warn" if fuera else "ok",
         "explica": "Boletos de medios que se concilian con Payway (Visa, Mastercard y Modo por Decidir) que no aparecen en la conciliación. Puede ser venta de los últimos días todavía no procesada, una anulación sin cobro o un faltante a revisar con Ema. Naranja, American Express y Cabal no entran acá: van al resto porque no las liquida Payway."},
        {"id": "sin_venta", "titulo": "Conciliación con boletos que no están en la venta", "cantidad": len(sin_venta),
         "importe": round(sum(x["importeCobrado"] or 0 for x in sin_venta), 2), "nivel": "warn" if sin_venta else "ok",
         "explica": f"Boletos que usa la conciliación pero no figuran en la venta completa de {config.EMPRESA_NOMBRE}. Indica una diferencia entre las dos cargas."},
        {"id": "dias", "titulo": "Días sin venta cargada", "cantidad": len(faltan), "importe": None,
         "nivel": "bad" if faltan else "ok", "explica": f"Días del rango sin ningún boleto de {config.EMPRESA_NOMBRE}. Suele indicar que la carga no corrió."},
        {"id": "transp", "titulo": "Transportistas pendientes de aprobación", "cantidad": len(pendientes),
         "importe": round(sum(t["importe"] or 0 for t in pendientes), 2), "nivel": "bad" if pendientes else "ok",
         "explica": f"Transportistas nuevos detectados por su venta con el comercio {config.EMPRESA_NOMBRE}. Su venta NO se muestra hasta que el Admin confirme que son de {config.EMPRESA_NOMBRE} (o los excluya). Se avisa por mail."},
        {"id": "medios", "titulo": "Medios de pago nuevos (30 días)", "cantidad": len(medios_nuevos), "importe": None,
         "nivel": "warn" if medios_nuevos else "ok", "explica": "Combinaciones de comercio y forma de pago vistas por primera vez. Revisar si se concilian o van al resto."},
        {"id": "carga", "titulo": "Última carga de la venta", "cantidad": None, "importe": None,
         "nivel": "bad" if (ult and ult["mensaje_ventas"]) else "ok",
         "explica": (ult["mensaje_ventas"] if ult and ult["mensaje_ventas"] else f"Corrida #{ult['id']} · {ult['ventas'] or 0} boletos" if ult else "Sin corridas")},
        {"id": "amphora", "titulo": "Comparación contra AMPHORA", "cantidad": None, "importe": None, "nivel": "mu",
         "explica": "Pendiente: requiere un usuario de solo lectura en AMPHORA. Validado manualmente del 29/09 al 28/10: 15.578 de 15.579 boletos (falta el 151793863 del 06/10, informado a Ema)."},
    ]
    return {"desde": d, "hasta": h, "chequeos": chequeos, "fuera": fuera, "sin_venta": sin_venta, "dias_faltantes": faltan,
            "dias": dias, "transportistas": transp, "medios_nuevos": medios_nuevos}


@router.get("/api/control")
def control(desde: Optional[str] = None, hasta: Optional[str] = None, u: dict = Depends(requiere("admin", "supervisor"))):
    d, h = _rango(desde, hasta)
    return calcular_control(d, h)


class TranspIn(BaseModel):
    idTransportista: int
    estado: str


@router.put("/api/transportistas")
def revisar_transportista(body: TranspIn, req: Request, u: dict = Depends(requiere("admin"))):
    if body.estado not in ("aprobado", "excluido", "pendiente"):
        raise HTTPException(400, "Estado inválido")
    with db.conexion() as con:
        n = con.execute("UPDATE transportistas_plusmar SET estado=?, revisado_por=?, revisado_en=? WHERE idTransportista=?",
                        (body.estado, u["usuario"], datetime.now().strftime("%Y-%m-%d %H:%M:%S"), body.idTransportista)).rowcount
    if not n:
        raise HTTPException(404, "Transportista inexistente")
    auditar(u["usuario"], ip_de(req), "transportista", f"{body.idTransportista}={body.estado}")
    return {"ok": True}


# ------------------------------------------------------------------ switch de medios de pago (solo Admin)
@router.get("/api/medios-switch")
def medios_switch(u: dict = Depends(requiere("admin"))):
    """Todos los medios (también los apagados), con su venta de los 180 días guardados."""
    with db.conexion() as con:
        filas = _rows(con, """SELECT m.medio, m.comercio, m.formaPago, m.conciliado, m.cobertura, m.visible, m.visible_por, m.visible_en,
                    m.primera_vez,
                    COUNT(v.idUnicoAmph) boletos, ROUND(IFNULL(SUM(v.importeCobrado),0),2) importe, MAX(v.fecha_base) ultima_venta
                FROM medios_venta m
                LEFT JOIN ventas_plusmar_todo v ON v.medio = m.medio
                LEFT JOIN transportistas_plusmar tp ON tp.idTransportista = v.idTransportista
                WHERE v.idUnicoAmph IS NULL OR tp.estado = 'aprobado'
                GROUP BY m.medio ORDER BY importe DESC""")
    tot = round(sum(f["importe"] or 0 for f in filas), 2)
    vis = round(sum(f["importe"] or 0 for f in filas if f["visible"]), 2)
    return {"filas": filas, "totales": {
        "importe_todo": tot, "importe_visible": vis, "importe_apagado": round(tot - vis, 2),
        "boletos_todo": sum(f["boletos"] for f in filas), "boletos_visible": sum(f["boletos"] for f in filas if f["visible"]),
        "medios": len(filas), "apagados": sum(1 for f in filas if not f["visible"])}}


class SwitchIn(BaseModel):
    medio: str
    visible: bool


@router.put("/api/medios-switch")
def cambiar_switch(body: SwitchIn, req: Request, u: dict = Depends(requiere("admin"))):
    with db.conexion() as con:
        n = con.execute("UPDATE medios_venta SET visible=?, visible_por=?, visible_en=? WHERE medio=?",
                        (1 if body.visible else 0, u["usuario"], datetime.now().strftime("%Y-%m-%d %H:%M:%S"), body.medio)).rowcount
    if not n:
        raise HTTPException(404, "Medio inexistente")
    auditar(u["usuario"], ip_de(req), "medio_switch", f"{body.medio}={'prendido' if body.visible else 'apagado'}")
    return {"ok": True}
