"""v37 — Revisión para Contact Center (pedido de Rodrigo, 16/11/2026).

Desde la tarjeta "Cobro sin venta" de la justificación (o desde el detalle de una operación en ese estado) se arma un
mail neutral con los datos de las operaciones para que Contact Center las revise, se envía al mail que carga el Admin
en Sincronización, y cada operación queda con un caso abierto en Casos y reclamos para el seguimiento.

El texto del mail solo describe hechos y pide revisión: no afirma la causa, no promete reintegros y no asume quién
resuelve (quien responde no siempre es quien decide: puede decidir la empresa o Payway). Al cerrar el caso se indica
"Resuelto por".

Trazabilidad: cada envío queda en la tabla contact_envios (fecha, usuario, destinatarios, asunto, texto completo y
operaciones), en una nota de cada caso y en la auditoría.
"""
import html
import json
from datetime import datetime, timedelta
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from . import config, db
from .main_deps import auditar, ip_de, requiere

router = APIRouter()

CLAVE_DEST = "contact_destinatarios"
ESTADO = "SOLO_PAYWAY"          # "Cobro sin venta": Payway cobró y no hay venta en el sistema
TIPO = "Venta"                  # las devoluciones van a otra tarjeta ("Devoluciones de Payway sin registrar en ventas")
MAX_OPS = 50                    # operaciones por mail
MAX_ENVIOS_HORA = 20            # por usuario


def _ahora():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _cfg(con, clave, defecto=""):
    r = con.execute("SELECT valor FROM config WHERE clave=?", (clave,)).fetchone()
    return r[0] if r and r[0] is not None else defecto


def _dest(con):
    return [x.strip() for x in _cfg(con, CLAVE_DEST).split(",") if x.strip()]


def _f(v):
    """Fecha para el mail: dd/mm/aaaa."""
    v = str(v or "")[:10]
    return f"{v[8:10]}/{v[5:7]}/{v[0:4]}" if len(v) == 10 and v[4] == "-" else (v or "—")


def _p(v):
    if v is None:
        return "—"
    s = f"{abs(float(v)):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return ("−$ " if float(v) < 0 else "$ ") + s


# ------------------------------------------------------------------ configuración (Admin)
class ContactCfg(BaseModel):
    destinatarios: str = ""


@router.get("/api/contact/config")
def contact_config(u: dict = Depends(requiere("admin", "supervisor"))):
    from .extras import smtp_listo
    with db.conexion() as con:
        return {"destinatarios": _cfg(con, CLAVE_DEST), "smtp_configurado": smtp_listo()}


@router.put("/api/contact/config")
def guardar_contact_config(body: ContactCfg, req: Request, u: dict = Depends(requiere("admin"))):
    dest = [x.strip() for x in body.destinatarios.replace(";", ",").split(",") if x.strip()]
    if any("@" not in x or " " in x or len(x) > 120 for x in dest) or len(dest) > 10:
        raise HTTPException(400, "Revisá los mails (separados por coma, máximo 10)")
    with db.conexion() as con:
        con.execute("INSERT OR REPLACE INTO config VALUES (?, ?)", (CLAVE_DEST, ", ".join(dest)))
    auditar(u["usuario"], ip_de(req), "contact_config", ", ".join(dest))
    return {"ok": True}


# ------------------------------------------------------------------ operaciones
class ContactIn(BaseModel):
    desde: Optional[str] = None
    hasta: Optional[str] = None
    canal: Optional[str] = None
    orderIdgral: Optional[str] = None     # una sola operación (desde el detalle)
    nota: Optional[str] = ""
    confirmar_reenvio: bool = False


def _operaciones(con, b: ContactIn):
    """Operaciones "Cobro sin venta" a enviar, con lo que ya tiene el tablero. Usa la vista del usuario (alcance y
    comercio elegidos) igual que la tarjeta de la justificación."""
    from .main import _filtros
    cols = """orderIdgral, tipo_operacion, MIN(fecha_compra_payway) fecha_compra, MAX(nro_comercio) comercio,
              MAX(tarjeta_payway) tarjeta, MAX(autorizacion_payway) autorizacion, MAX(comprobante_payway) cupon,
              ROUND(SUM(IFNULL(importe_payway,0)),2) importe, MAX(nro_liq) liquidacion, MAX(fecha_de_pago) fecha_pago,
              MAX(estado_pago) estado_pago, MAX(lote) lote"""
    if b.orderIdgral:
        oid = b.orderIdgral.strip()[:128]
        filas = con.execute(f"""SELECT {cols} FROM conciliacion WHERE orderIdgral=? AND tipo_operacion=?
                                AND estado_conciliacion=? GROUP BY orderIdgral, tipo_operacion""",
                            (oid, TIPO, ESTADO)).fetchall()
    else:
        w, p, _, _ = _filtros(b.desde, b.hasta, canal=b.canal or None, motivo=ESTADO)
        filas = con.execute(f"""SELECT {cols} FROM conciliacion WHERE {w} AND estado_conciliacion=? AND tipo_operacion=?
                                GROUP BY orderIdgral, tipo_operacion ORDER BY MIN(fecha_compra_payway), orderIdgral""",
                            p + [ESTADO, TIPO]).fetchall()
    ops = [dict(r) for r in filas]
    for o in ops:
        r = con.execute("""SELECT n.fecha FROM casos c JOIN casos_notas n ON n.caso_id = c.id
                           WHERE c.case_key=? AND n.texto LIKE 'Enviado a Contact Center%' ORDER BY n.id DESC LIMIT 1""",
                        (f"{o['orderIdgral']}|{o['tipo_operacion']}",)).fetchone()
        o["enviado_antes"] = r[0] if r else None
    return ops


def _armar(ops, nota):
    n = len(ops)
    asunto = f"Conciliador {config.EMPRESA_NOMBRE} · Revisión de cobro sin venta · {n} operaci{'ón' if n == 1 else 'ones'}"
    cab = ["Fecha de compra", "Orden", "Comercio", "Tarjeta", "Autorización", "Cupón", "Importe", "Liquidación", "Pagado por Payway"]
    filas = [[_f(o["fecha_compra"]), o["orderIdgral"] or "—", o["comercio"] or "—", o["tarjeta"] or "—",
              o["autorizacion"] or "—", (o["cupon"] or "—").lstrip("0") or "0", _p(o["importe"]),
              o["liquidacion"] or "—", _f(o["fecha_pago"]) if o["fecha_pago"] else "pendiente"] for o in ops]
    intro = (f"Hola, en la conciliación de {config.EMPRESA_NOMBRE} con Payway "
             + ("aparece un cobro" if n == 1 else f"aparecen {n} cobros")
             + " sin una venta asociada en el sistema. Les pedimos revisar"
             + (" la operación." if n == 1 else " estas operaciones."))
    cierre = "Cuando tengan novedades, indíquennos qué se encontró, qué se resolvió y quién lo resolvió."
    nota = (nota or "").strip()[:1500]
    th = "".join(f"<th style='padding:6px 8px;border:1px solid #d0d5dd;background:#f2f4f7;text-align:left'>{html.escape(c)}</th>" for c in cab)
    tr = "".join("<tr>" + "".join(
        f"<td style='padding:6px 8px;border:1px solid #d0d5dd{';text-align:right' if i == 6 else ''}'>{html.escape(str(v))}</td>"
        for i, v in enumerate(f)) + "</tr>" for f in filas)
    cuerpo_html = (f"<div style='font-family:Segoe UI,Arial,sans-serif;font-size:14px;color:#101828;max-width:900px'>"
                   f"<p>{html.escape(intro)}</p>"
                   f"<table style='border-collapse:collapse;font-size:13px'><tr>{th}</tr>{tr}</table>"
                   + (f"<p style='white-space:pre-wrap'>{html.escape(nota)}</p>" if nota else "")
                   + f"<p>{html.escape(cierre)}</p>"
                   f"<p style='color:#667085;font-size:12px'>Enviado desde el conciliador de {html.escape(config.EMPRESA_NOMBRE)}."
                   f" La tarjeta va enmascarada (6 primeros y 4 últimos dígitos).</p></div>")
    texto = (intro + "\n\n" + " | ".join(cab) + "\n" + "\n".join(" | ".join(str(v) for v in f) for f in filas)
             + ("\n\n" + nota if nota else "") + "\n\n" + cierre + "\n")
    return asunto, cuerpo_html, texto


@router.post("/api/contact/preparar")
def preparar(b: ContactIn, u: dict = Depends(requiere("admin", "supervisor"))):
    from .extras import smtp_listo
    with db.conexion() as con:
        ops = _operaciones(con, b)
        dest = _dest(con)
    if not ops:
        raise HTTPException(404, "No hay operaciones de cobro sin venta para enviar con estos filtros")
    asunto, cuerpo_html, texto = _armar(ops[:MAX_OPS], b.nota)
    return {"asunto": asunto, "html": cuerpo_html, "texto": texto, "operaciones": ops[:MAX_OPS], "total": len(ops),
            "max": MAX_OPS, "destinatarios": dest, "smtp_configurado": smtp_listo(),
            "ya_enviadas": sum(1 for o in ops[:MAX_OPS] if o["enviado_antes"])}


@router.post("/api/contact/enviar")
def enviar(b: ContactIn, req: Request, u: dict = Depends(requiere("admin", "supervisor"))):
    from .extras import MOTIVO_CONTACT, enviar_correo
    with db.conexion() as con:
        ops = _operaciones(con, b)[:MAX_OPS]
        dest = _dest(con)
        hace_1h = (datetime.now() - timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S")
        n_hora = con.execute("SELECT COUNT(*) FROM contact_envios WHERE usuario=? AND fecha >= ?", (u["usuario"], hace_1h)).fetchone()[0]
    if not ops:
        raise HTTPException(404, "No hay operaciones de cobro sin venta para enviar con estos filtros")
    if not dest:
        raise HTTPException(400, "Falta cargar el mail de Contact Center en Sincronización")
    if n_hora >= MAX_ENVIOS_HORA:
        raise HTTPException(429, "Demasiados envíos en la última hora: probá más tarde")
    previas = [o for o in ops if o["enviado_antes"]]
    if previas and not b.confirmar_reenvio:
        raise HTTPException(409, f"{len(previas)} de las operaciones ya se enviaron antes (la última el "
                                 f"{_f(max(o['enviado_antes'] for o in previas))}). Confirmá el reenvío.")
    asunto, cuerpo_html, texto = _armar(ops, b.nota)
    try:
        enviar_correo(dest, asunto, cuerpo_html, texto)
    except RuntimeError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(502, f"No se pudo enviar: {str(e)[:200]}")
    ahora = _ahora()
    nota = (b.nota or "").strip()
    with db.conexion() as con:
        cur = con.execute("""INSERT INTO contact_envios (fecha, usuario, destinatarios, asunto, texto, operaciones, ops)
                             VALUES (?,?,?,?,?,?,?)""",
                          (ahora, u["usuario"], ", ".join(dest), asunto, texto, len(ops),
                           json.dumps([o["orderIdgral"] for o in ops])))
        envio_id = cur.lastrowid
        abiertos = 0
        for o in ops:
            key = f"{o['orderIdgral']}|{o['tipo_operacion']}"
            c = con.execute("SELECT id, estado FROM casos WHERE case_key=?", (key,)).fetchone()
            if c:
                cid, estado = c["id"], c["estado"]
            else:
                cid = con.execute("""INSERT INTO casos (case_key, orderIdgral, tipo_operacion, localizador, motivo, estado,
                        responsable, importe, creado_en, creado_por, actualizado_en) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                                  (key, o["orderIdgral"], o["tipo_operacion"], "", MOTIVO_CONTACT, "Pendiente",
                                   u["usuario"][:60], o["importe"], ahora, u["usuario"], ahora)).lastrowid
                estado = "Pendiente"
                abiertos += 1
            con.execute("UPDATE casos SET actualizado_en=? WHERE id=?", (ahora, cid))
            con.execute("INSERT INTO casos_notas (caso_id, fecha, usuario, estado, texto) VALUES (?,?,?,?,?)",
                        (cid, ahora, u["usuario"], estado,
                         (f"Enviado a Contact Center ({', '.join(dest)}) · envío #{envio_id} · asunto: {asunto}"
                          + (f" · nota: {nota}" if nota else ""))[:2000]))
    auditar(u["usuario"], ip_de(req), "contact_envio", f"#{envio_id} {len(ops)} operaciones a {', '.join(dest)}")
    return {"ok": True, "envio": envio_id, "operaciones": len(ops), "casos_abiertos": abiertos, "enviado_a": dest}


@router.get("/api/contact/envios")
def envios(u: dict = Depends(requiere("admin", "supervisor"))):
    with db.conexion() as con:
        filas = [dict(r) for r in con.execute(
            "SELECT id, fecha, usuario, destinatarios, asunto, operaciones FROM contact_envios ORDER BY id DESC LIMIT 200").fetchall()]
    return {"envios": filas}


@router.get("/api/contact/envios/{eid}")
def envio(eid: int, u: dict = Depends(requiere("admin", "supervisor"))):
    with db.conexion() as con:
        r = con.execute("SELECT * FROM contact_envios WHERE id=?", (eid,)).fetchone()
    if not r:
        raise HTTPException(404, "No existe")
    d = dict(r)
    d["ops"] = json.loads(d["ops"] or "[]")
    return d
