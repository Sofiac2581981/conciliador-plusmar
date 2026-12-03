"""API del Conciliador Payway (una instancia por empresa, v27). Lee solo la base propia (SQLite); nunca consulta 10.1.10.119."""
import csv
import io
import re
import threading
import urllib.error
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel

from . import config, db, security, sync

app = FastAPI(title=f"Conciliador Payway {config.EMPRESA_NOMBRE}", docs_url=None, redoc_url=None, openapi_url=None)
DIST = config.BASE_DIR / "frontend" / "dist"

SIN_PRES = "Sin presentación"
# v31: cómo se llama cada estado de conciliación cuando justifica la diferencia neta (Importe Payway - Venta bruta)
JUSTIFICACION = {"SOLO_VENTA": "Venta sin cobro", "SOLO_PAYWAY": "Cobro sin venta", "DIF_IMPORTE": "Diferencia de importe",
                 "DIF_FECHA": "Cobro o venta en otra fecha", "DUPLICADO": "Duplicados", "CONCILIA": "Diferencia en conciliadas",
                 "autoconciliado_Venta": "Autoconciliado (ventas)", "autoconciliado_Payway": "Autoconciliado (Payway)"}
DETALLE_COLS = ["id_conciliacion", "fecha_base", "fechaVenta", "tipo_operacion", "estadoTicket", "orderIdgral",
                "localizador", "Boletos", "Origen", "Destino", "detallePago", "NroTarj", "autTarj", "cuponTarj",
                "importeOrig", "importeServiceCharge", "importeDescuento", "importeRecargo", "importeCobrado",
                "cuotas", "id_payway", "fecha_compra_payway", "tarjeta_payway", "autorizacion_payway",
                "comprobante_payway", "importe_payway", "fecha_estimada_pago", "fecha_de_pago", "estado_conciliacion",
                "estado_payway", "estado_pago", "regla_match", "cant_candidatos", "diferencia_importe",
                "diferencia_dias", "dias_cobro", "bucket_cobro", "nro_liq", "fecha_liquidacion", "lote",
                "nro_comercio", "mailTitular"]


@app.on_event("startup")
def _startup():
    db.init_db()
    if config.MOD_COMMANDER:   # v44: estadísticas pendientes y retención del Commander
        try:
            from .commander import mantenimiento
            mantenimiento()
        except Exception as e:  # nunca frenar el arranque por la limpieza
            print("commander mantenimiento:", e)


COOKIE_VISTA = "cp_vista"
COOKIE_COMERCIO = "cp_comercio"
# v30: la venta completa no tiene número de comercio: sus módulos ignoran el selector (si no, mezclarían venta total
# con conciliación filtrada)
RUTAS_VENTA = {"/api/resto", "/api/resto.csv", "/api/control", "/api/medios", "/api/medios-switch", "/api/transportistas"}


def _vista_del_pedido(req: Request) -> str:
    """v23: solo un Admin activo puede ver la vista completa (todo, también los medios apagados). Arranca en completa
    y pasa a "plusmar" si eligió "Como lo ve PLUSMAR" (cookie cp_vista=plusmar). El rol se toma de la base, nunca del
    navegador: un usuario de PLUSMAR siempre queda en su alcance aunque mande la cookie."""
    if not req.url.path.startswith("/api/") or req.cookies.get(COOKIE_VISTA) == "plusmar":
        return "plusmar"
    tok = req.cookies.get(security.COOKIE)
    data = security.leer_token(tok) if tok else None
    if not data:
        return "plusmar"
    with db.vista_plusmar(), db.conexion() as con:
        u = con.execute("SELECT rol, activo FROM usuarios WHERE usuario=?", (data["sub"],)).fetchone()
    return "completa" if (u and u["activo"] and u["rol"] == "admin") else "plusmar"


@app.middleware("http")
async def _alcance_por_usuario(req: Request, call_next):
    from starlette.concurrency import run_in_threadpool
    vista = await run_in_threadpool(_vista_del_pedido, req)
    # v27: número de comercio elegido en el selector (solo si la instancia lo tiene prendido; valor validado)
    comercio = None
    if config.SELECTOR_COMERCIO and req.url.path.startswith("/api/") and req.url.path not in RUTAS_VENTA:
        comercio = db.comercio_valido(req.cookies.get(COOKIE_COMERCIO))
    tok = db.VISTA.set(vista)
    tok_c = db.COMERCIO.set(comercio)
    try:
        resp = await call_next(req)
    finally:
        db.COMERCIO.reset(tok_c)
        db.VISTA.reset(tok)
    if req.url.path.startswith("/api/"):
        resp.headers["X-Vista"] = vista
        if config.SELECTOR_COMERCIO:
            resp.headers["X-Comercio"] = comercio or "todos"
    return resp


# ---------------------------------------------------------------- utilidades
from .main_deps import auditar, ip_de as _ip, requiere, usuario_actual  # noqa: E402


def _rango(desde: Optional[str], hasta: Optional[str]):
    h = date.fromisoformat(hasta) if hasta else date.today()
    d = date.fromisoformat(desde) if desde else h - timedelta(days=29)
    if d > h:
        raise HTTPException(400, "Rango de fechas inválido")
    return d.isoformat(), h.isoformat()


def _cond_canal(col_orden, canal):
    """La conciliación no trae canal: se toma de la venta de la misma orden. La subconsulta no depende de la fila
    (se resuelve una sola vez, con índice), por eso es rápida aunque haya muchos renglones.
    'Sin canal' = órdenes sin venta con canal (por ejemplo, lo que está solo en Payway): así la suma de todos da el total."""
    if canal == "Sin canal":
        return (f"({col_orden} IS NULL OR {col_orden} NOT IN (SELECT orderIdgral FROM ventas_plusmar "
                f"WHERE orderIdgral IS NOT NULL AND IFNULL(canal, 'Sin canal') <> 'Sin canal'))")
    return f"{col_orden} IN (SELECT orderIdgral FROM ventas_plusmar WHERE canal = ? AND orderIdgral IS NOT NULL)"


def _par_canal(canal):
    return [] if canal == "Sin canal" else [canal]


# ---------------------------------------------------------------- v32: motivo de cada diferencia
# Clasifica cada renglón para justificar la diferencia neta separando lo explicado de lo que hay que analizar:
#   PRUEBA            tarjeta cargada como de prueba (Admin, módulo Sincronización)
#   VENTA_OTRA_FECHA  devolución sin cobro cuya venta (misma orden y boleto, importe opuesto, también sin cobro) es de
#                     otra fecha fuera del rango: se anulan entre sí
#   DEVOL_OTRA_FECHA  lo mismo visto desde la venta (la devolución está en otra fecha)
#   SIN_DATOS_PAYWAY  venta sin cobro con una tarjeta que Payway no informa a esta instancia (BINES/MARCAS_SIN_PAYWAY)
#   DEVOL_PEND_PAYWAY v36 (pedido de Rodrigo, 16/11/2026): devolución hecha en ventas que Payway todavía no procesó
#                     (antes sumada en "Venta sin cobro")
#   DEVOL_SIN_VENTA   v36: devolución que hizo Payway y no figura en ventas (antes sumada en "Cobro sin venta")
#   TEMPORAL          v38 (análisis de Rodrigo, 17/11/2026): la orden tiene diferencia dentro del rango pero cierra en
#                     cero con toda su historia guardada (venta, devoluciones y Payway de cualquier fecha). Es una
#                     diferencia de corte de fechas, no real: ej. dos devoluciones en días distintos, o un pago
#                     rechazado y su reverso (autoconciliado). Se evalúa con los datos guardados hasta hoy.
#   PEND_PRESENTACION v38: venta sin cobro con menos de PLAZO_PRESENTACION_DIAS desde la venta: Payway todavía no la
#                     presentó y está dentro del plazo normal.
#   DEVOL_EN_PLAZO    v39: devolución hecha en ventas con menos de PLAZO_DEVOLUCION_DIAS: Payway todavía no la
#                     procesó y está dentro del plazo. Pasado el plazo va a DEVOL_PEND_PAYWAY (a analizar).
#   el resto          su estado de conciliación (SOLO_VENTA, SOLO_PAYWAY, DIF_IMPORTE, ...)
MOTIVO_TEXTO = {"PRUEBA": "Pruebas de test", "VENTA_OTRA_FECHA": "Venta en otra fecha", "DEVOL_OTRA_FECHA": "Devolución en otra fecha",
                "SIN_DATOS_PAYWAY": "Tarjeta sin datos de Payway",
                "DEVOL_PEND_PAYWAY": "Devoluciones pendientes en Payway",
                "DEVOL_SIN_VENTA": "Devoluciones de Payway sin registrar en ventas",
                "TEMPORAL": "Diferencias temporales",
                "PEND_PRESENTACION": "Pendiente de presentación",
                "DEVOL_EN_PLAZO": "Devoluciones en plazo de Payway",
                "CONCILIA_EXACTA": "Conciliadas sin diferencia"}
# v36: estado de conciliación del que sale cada motivo (para la leyenda de la tarjeta y el filtro por estado)
MOTIVO_ESTADO = {"DEVOL_PEND_PAYWAY": "SOLO_VENTA", "DEVOL_SIN_VENTA": "SOLO_PAYWAY", "PEND_PRESENTACION": "SOLO_VENTA",
                 "DEVOL_EN_PLAZO": "SOLO_VENTA", "CONCILIA_EXACTA": "CONCILIA"}
MOTIVOS_EXPLICADOS = {"PRUEBA", "VENTA_OTRA_FECHA", "DEVOL_OTRA_FECHA", "TEMPORAL", "PEND_PRESENTACION", "DEVOL_EN_PLAZO"}

# v38: órdenes con diferencia dentro del rango que cierran en cero con toda su historia guardada
_DIF_ORDEN = "SUM(IFNULL(importe_payway,0)) - SUM(IFNULL(importeCobrado,0))"
_COND_TEMPORAL = f"""conciliacion.orderIdgral IN (
            SELECT r.orderIdgral FROM
              (SELECT orderIdgral FROM conciliacion WHERE fecha_base BETWEEN ? AND ? AND orderIdgral IS NOT NULL
               GROUP BY orderIdgral HAVING ABS({_DIF_ORDEN}) >= 0.005) r
              JOIN (SELECT orderIdgral FROM conciliacion WHERE orderIdgral IS NOT NULL
                    GROUP BY orderIdgral HAVING ABS({_DIF_ORDEN}) < 0.01) t ON t.orderIdgral = r.orderIdgral)"""


# v40: operaciones del rango cuya diferencia (Payway - venta) no es cero
_COND_OP_DIF = f"""conciliacion.op_key IN (
            SELECT op_key FROM conciliacion WHERE fecha_base BETWEEN ? AND ? AND op_key IS NOT NULL
            GROUP BY op_key HAVING ABS({_DIF_ORDEN}) >= 0.005)"""


def _tarjetas_prueba():
    with db.conexion() as con:
        return [r[0] for r in con.execute("SELECT tarjeta FROM operaciones_prueba ORDER BY tarjeta").fetchall()]


def motivo_sql(d, h, prueba=None):
    """Expresión SQL (sobre la vista conciliacion) con el motivo de cada renglón, y sus parámetros en orden."""
    prueba = _tarjetas_prueba() if prueba is None else prueba
    bines = sorted(config.BINES_SIN_PAYWAY)
    marcas = config.MARCAS_SIN_PAYWAY
    # v38: una conciliada de una orden con diferencia temporal va a TEMPORAL (antes quedaba en "Diferencia en conciliadas")
    # v40: dentro de las conciliadas se separan las que tienen diferencia (Payway - venta de la operación distinto de
    # cero) de las exactas. Antes la tarjeta "Diferencia en conciliadas" contaba y filtraba todas las conciliadas (miles)
    # y no había forma de encontrar las pocas que suman el importe; ahora el clic muestra solo esas.
    partes = [f"CASE WHEN estado_conciliacion = 'CONCILIA' AND NOT {_COND_TEMPORAL} THEN "
              f"CASE WHEN {_COND_OP_DIF} THEN 'CONCILIA' ELSE 'CONCILIA_EXACTA' END"]
    par = [d, h, d, h]
    if prueba:
        ph = ",".join("?" * len(prueba))
        partes.append(f"WHEN IFNULL(NroTarj,'') IN ({ph}) OR IFNULL(tarjeta_payway,'') IN ({ph}) THEN 'PRUEBA'")
        par += prueba + prueba
    partes.append("""WHEN estado_conciliacion = 'SOLO_VENTA' AND Boletos IS NOT NULL AND EXISTS (
            SELECT 1 FROM conciliacion_todo o WHERE o.orderIdgral = conciliacion.orderIdgral AND o.Boletos = conciliacion.Boletos
              AND o.tipo_operacion <> conciliacion.tipo_operacion AND o.estado_conciliacion = 'SOLO_VENTA'
              AND (o.fecha_base < ? OR o.fecha_base > ?)
              AND ABS(IFNULL(o.importeCobrado,0) + IFNULL(conciliacion.importeCobrado,0)) < 0.01)
          THEN CASE WHEN tipo_operacion = 'Devolucion' THEN 'VENTA_OTRA_FECHA' ELSE 'DEVOL_OTRA_FECHA' END""")
    par += [d, h]
    cond = []
    if bines:
        cond.append(f"substr(IFNULL(NroTarj,''),1,6) IN ({','.join('?' * len(bines))})")
        par += bines
    for m in marcas:
        cond.append("UPPER(IFNULL(tarjeta_marca,'')) LIKE ?")
        par.append(f"%{m}%")
    if cond:
        partes.append(f"WHEN estado_conciliacion = 'SOLO_VENTA' AND ({' OR '.join(cond)}) THEN 'SIN_DATOS_PAYWAY'")
    # v38: diferencias de corte de fechas (la orden cierra en cero con toda su historia)
    partes.append(f"WHEN {_COND_TEMPORAL} THEN 'TEMPORAL'")
    par += [d, h]
    # v38: venta sin cobro dentro del plazo normal de presentación de Payway
    partes.append("WHEN estado_conciliacion = 'SOLO_VENTA' AND tipo_operacion = 'Venta' AND fechaVenta IS NOT NULL "
                  "AND julianday(?) - julianday(substr(fechaVenta,1,10)) < ? THEN 'PEND_PRESENTACION'")
    par += [date.today().isoformat(), config.PLAZO_PRESENTACION_DIAS]
    # v39: devolución dentro del plazo de procesamiento de Payway
    partes.append("WHEN estado_conciliacion = 'SOLO_VENTA' AND tipo_operacion = 'Devolucion' AND fechaVenta IS NOT NULL "
                  "AND julianday(?) - julianday(substr(fechaVenta,1,10)) < ? THEN 'DEVOL_EN_PLAZO'")
    par += [date.today().isoformat(), config.PLAZO_DEVOLUCION_DIAS]
    # v36: las devoluciones se separan de las ventas en "Venta sin cobro" y en "Cobro sin venta"
    partes.append("WHEN estado_conciliacion = 'SOLO_VENTA' AND tipo_operacion = 'Devolucion' THEN 'DEVOL_PEND_PAYWAY'")
    partes.append("WHEN estado_conciliacion = 'SOLO_PAYWAY' AND tipo_operacion = 'Devolucion' THEN 'DEVOL_SIN_VENTA'")
    partes.append("ELSE IFNULL(estado_conciliacion,'') END")
    return "(" + " ".join(partes) + ")", par


def _filtros(desde, hasta, estado=None, estado_pago=None, tipo=None, q=None, ticket=None, bucket=None, canal=None, motivo=None):
    d, h = _rango(desde, hasta)
    w, p = ["fecha_base BETWEEN ? AND ?"], [d, h]
    if motivo:
        expr, par = motivo_sql(d, h)
        w.append(f"{expr} = ?"); p.extend(par + [motivo])
    if canal:
        w.append(_cond_canal("conciliacion.orderIdgral", canal)); p.extend(_par_canal(canal))
    if estado:
        w.append("estado_conciliacion = ?"); p.append(estado)
    if estado_pago:
        w.append("estado_pago = ?"); p.append(estado_pago)
    if tipo:
        w.append("tipo_operacion = ?"); p.append(tipo)
    if ticket:
        w.append("estadoTicket = ?"); p.append(ticket)
    if bucket:
        w.append("bucket_cobro = ?"); p.append(float(bucket))
    if q:
        q = q.strip()[:60]
        w.append("(localizador LIKE ? OR orderIdgral LIKE ? OR Boletos LIKE ? OR autTarj LIKE ? "
                 "OR autorizacion_payway LIKE ? OR nro_liq LIKE ? OR cuponTarj LIKE ?)")
        p.extend([f"%{q}%"] * 7)
    return " AND ".join(w), p, d, h


def _rows(con, sql, params=()):
    return [dict(r) for r in con.execute(sql, params).fetchall()]


def etiqueta_visible(v):
    """Nombre que ve PLUSMAR: nunca se muestra la palabra original, siempre 'Valor en revisión'.
    v27: solo si la instancia lo pide (RENOMBRAR_CONTRACARGO=1, el valor por defecto)."""
    if config.RENOMBRAR_CONTRACARGO and isinstance(v, str) and v.lower().startswith("contracargo"):
        return "Valor en revisión"
    return v


def _r(v):
    return round(v, 2) if isinstance(v, float) else v


# ---------------------------------------------------------------- auth
class LoginIn(BaseModel):
    usuario: str
    password: str


@app.post("/api/auth/login")
def login(body: LoginIn, req: Request, resp: Response):
    ip = _ip(req)
    if security.ip_bloqueada(ip):
        raise HTTPException(429, "Demasiados intentos. Esperá 10 minutos.")
    with db.conexion() as con:
        u = con.execute("SELECT * FROM usuarios WHERE usuario=?", (body.usuario.strip().lower(),)).fetchone()
        ok = bool(u) and u["activo"] and security.verify_password(body.password, u["hash"])
        if ok:
            con.execute("UPDATE usuarios SET ultimo_login=? WHERE id=?",
                        (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), u["id"]))
    if not ok:
        # v24: el intento fallido se registra en su propia transacción. Antes se insertaba dentro de la conexión que
        # se deshacía al lanzar el error 401, y el intento no quedaba en Auditoría.
        security.registrar_fallo(ip)
        auditar(body.usuario[:60], ip, "login_fallido", "")
        raise HTTPException(401, "Usuario o contraseña incorrectos")
    security.limpiar_ip(ip)
    token = security.crear_token(u["usuario"], u["rol"])
    resp.set_cookie(security.COOKIE, token, httponly=True, secure=config.COOKIE_SECURE, samesite="strict",
                    max_age=config.SESSION_HORAS * 3600, path="/")
    auditar(u["usuario"], ip, "login", "")
    return {"usuario": u["usuario"], "nombre": u["nombre"], "rol": u["rol"]}


@app.post("/api/auth/logout")
def logout(resp: Response):
    resp.delete_cookie(security.COOKIE, path="/")
    return {"ok": True}


@app.get("/api/auth/me")
def me(u: dict = Depends(usuario_actual)):
    return u


# ---------------------------------------------------------------- v27: datos de la instancia y comercios
@app.get("/api/marca")
def marca():
    """Sin sesión: solo el nombre que se muestra en la pantalla de ingreso. Nada más."""
    return {"empresa_nombre": config.EMPRESA_NOMBRE}


@app.get("/api/config")
def config_instancia(u: dict = Depends(usuario_actual)):
    if u["rol"] == "externo":  # v40: el usuario externo solo necesita saber de qué empresa es y que tiene su módulo
        return {"empresa": config.EMPRESA, "empresa_nombre": config.EMPRESA_NOMBRE, "mod_commander": config.MOD_COMMANDER,
                "mod_ventas": False, "mod_contracargos": False, "mod_desglose": False, "selector_comercio": False,
                "commander_esperados": [{"empresa": e, "canal": c} for e, c in config.COMMANDER_ESPERADOS],
                "commander_resuelto_por": config.COMMANDER_RESUELTO_POR, "commander_agencias": config.COMMANDER_AGENCIAS}
    datos = config.publica()
    if u["rol"] != "admin":  # los datos técnicos solo los ve el Admin (manual técnico)
        for k in ("carpeta", "servicio", "puerto", "sp", "db_host", "sp_liquidaciones", "establecimientos", "sp_liquidaciones_detalle"):
            datos.pop(k, None)
    return datos


@app.get("/api/comercios")
def comercios(u: dict = Depends(usuario_actual)):
    """Números de comercio guardados, para el selector. Se lee la tabla sin el filtro de comercio del pedido
    (prefijo main.), respetando el alcance del usuario."""
    if not config.SELECTOR_COMERCIO:
        return {"activo": False, "comercios": []}
    base = "main.conciliacion_todo" if db.VISTA.get() == "completa" else "main.conciliacion"
    with db.conexion() as con:
        # alias nro_elegible: "comercio" ya es una columna de la tabla (nombre del comercio), no se puede reusar
        # v35: se agrupa por el comercio efectivo (el de Payway o el asignado por marca de tarjeta); "sin" aparece
        # solo si quedan ventas sin comercio
        filas = _rows(con, f"""SELECT IFNULL({db.comercio_efectivo_sql("t0")}, '{db.SIN_COMERCIO}') AS nro_elegible, COUNT(DISTINCT op_key) operaciones,
                ROUND(SUM(IFNULL(importeCobrado,0)),2) venta, MIN(fecha_base) desde, MAX(fecha_base) hasta
                FROM {base} t0 GROUP BY 1 ORDER BY (nro_elegible = '{db.SIN_COMERCIO}'), operaciones DESC""")
        filas = [{"comercio": f.pop("nro_elegible"), **f} for f in filas]
    return {"activo": True, "elegido": db.COMERCIO.get() or "", "comercios": filas}


# ---------------------------------------------------------------- datos
@app.get("/api/estado")
def estado(u: dict = Depends(usuario_actual)):
    with db.conexion() as con:
        ult = con.execute("SELECT * FROM corridas WHERE estado='ok' ORDER BY id DESC LIMIT 1").fetchone()
        rng = con.execute("SELECT MIN(fecha_base) mn, MAX(fecha_base) mx, COUNT(*) n FROM conciliacion").fetchone()
    return {"ultima_corrida": dict(ult) if ult else None, "fecha_min": rng["mn"], "fecha_max": rng["mx"],
            "filas": rng["n"]}


@app.get("/api/kpis")
def kpis(desde: Optional[str] = None, hasta: Optional[str] = None, estado: Optional[str] = None,
         estado_pago: Optional[str] = None, tipo: Optional[str] = None, canal: Optional[str] = None,
         u: dict = Depends(usuario_actual)):
    w, p, d, h = _filtros(desde, hasta, estado, estado_pago, tipo, canal=canal)
    with db.conexion() as con:
        tot = dict(con.execute(f"""
            SELECT ROUND(SUM(IFNULL(importeCobrado,0)),2) venta_bruta,
                   COUNT(DISTINCT op_key) operaciones,
                   COUNT(DISTINCT Boletos) boletos,
                   ROUND(SUM(IFNULL(importe_payway,0)),2) importe_payway,
                   ROUND(SUM(CASE WHEN estado_conciliacion='CONCILIA' THEN ABS(IFNULL(importeCobrado,0)) END),2) conciliado_abs,
                   ROUND(SUM(CASE WHEN estado_conciliacion='SOLO_PAYWAY' THEN ABS(IFNULL(importe_payway,0))
                                  ELSE ABS(IFNULL(importeCobrado,0)) END),2) base_abs,
                   COUNT(DISTINCT CASE WHEN estado_conciliacion='CONCILIA' THEN op_key END) ops_conciliadas,
                   ROUND(SUM(CASE WHEN estado_pago='Pagado' THEN IFNULL(importe_payway,0) END),2) cobrado,
                   ROUND(SUM(CASE WHEN estado_pago='Pendiente de pago' THEN IFNULL(importe_payway,0) END),2) pendiente,
                   ROUND(SUM(CASE WHEN estado_pago=? THEN IFNULL(importeCobrado,0) END),2) sin_presentacion,
                   0 en_revision_tmp,
                   ROUND(SUM(CASE WHEN estado_conciliacion='CONCILIA' THEN IFNULL(importeCobrado,0) END),2) conciliado
            FROM conciliacion WHERE {w}""", [SIN_PRES] + p).fetchone())
        por_estado = _rows(con, f"""SELECT estado_conciliacion estado, COUNT(DISTINCT op_key) operaciones,
                ROUND(SUM(IFNULL(importeCobrado,0)),2) importe_cobrado, ROUND(SUM(IFNULL(importe_payway,0)),2) importe_payway
                FROM conciliacion WHERE {w} GROUP BY 1 ORDER BY 2 DESC""", p)
        por_pago = _rows(con, f"""SELECT estado_pago estado, COUNT(DISTINCT op_key) operaciones,
                ROUND(SUM(IFNULL(importeCobrado,0)),2) importe_cobrado, ROUND(SUM(IFNULL(importe_payway,0)),2) importe_payway
                FROM conciliacion WHERE {w} GROUP BY 1 ORDER BY 2 DESC""", p)
        # v32: justificación por motivo (separa pruebas, ventas/devoluciones de otra fecha y tarjetas sin datos de Payway)
        mexpr, mpar = motivo_sql(d, h)
        por_motivo = _rows(con, f"""SELECT {mexpr} motivo, COUNT(DISTINCT op_key) operaciones,
                ROUND(SUM(IFNULL(importeCobrado,0)),2) importe_cobrado, ROUND(SUM(IFNULL(importe_payway,0)),2) importe_payway
                FROM conciliacion WHERE {w} GROUP BY 1""", mpar + p)
        otras_fechas = {}
        for r in con.execute(f"""SELECT {mexpr} m, orderIdgral, Boletos, tipo_operacion FROM conciliacion
                WHERE {w} AND {mexpr} IN ('VENTA_OTRA_FECHA','DEVOL_OTRA_FECHA') LIMIT 500""", mpar + p + mpar).fetchall():
            for (f_,) in con.execute("""SELECT DISTINCT fecha_base FROM conciliacion_todo WHERE orderIdgral = ? AND Boletos = ?
                    AND tipo_operacion <> ? AND estado_conciliacion = 'SOLO_VENTA' AND (fecha_base < ? OR fecha_base > ?)""",
                                     (r[1], r[2], r[3], d, h)).fetchall():
                otras_fechas.setdefault(r[0], set()).add(f_)
        otras_fechas = {k: sorted(v)[:10] for k, v in otras_fechas.items()}
        por_ticket = _rows(con, f"""SELECT IFNULL(estadoTicket,'(sin dato)') estado, COUNT(DISTINCT op_key) operaciones,
                ROUND(SUM(IFNULL(importeCobrado,0)),2) importe_cobrado FROM conciliacion WHERE {w} GROUP BY 1 ORDER BY 2 DESC""", p)
        buckets = _rows(con, f"""SELECT CAST(bucket_cobro AS INTEGER) bucket, COUNT(DISTINCT op_key) operaciones,
                ROUND(SUM(IFNULL(importeCobrado,0)),2) importe_cobrado, ROUND(SUM(IFNULL(importe_payway,0)),2) importe_payway
                FROM conciliacion WHERE {w} GROUP BY 1 ORDER BY 1""", p)
        diario = _rows(con, f"""SELECT fecha_base fecha, ROUND(SUM(IFNULL(importeCobrado,0)),2) venta,
                ROUND(SUM(IFNULL(importe_payway,0)),2) payway, COUNT(DISTINCT op_key) operaciones
                FROM conciliacion WHERE {w} GROUP BY 1 ORDER BY 1""", p)
        cobros = _rows(con, """SELECT fecha_de_pago fecha, ROUND(SUM(IFNULL(importe_payway,0)),2) cobrado
                FROM conciliacion WHERE fecha_de_pago BETWEEN ? AND ? GROUP BY 1 ORDER BY 1""", [d, h])
        plazo = dict(con.execute(f"""SELECT ROUND(AVG(CASE WHEN es_fila_operacion=1 THEN dias_cobro END),1) promedio,
                MAX(dias_cobro) maximo FROM conciliacion WHERE {w} AND dias_cobro IS NOT NULL""", p).fetchone())
    with db.conexion() as con:
        # Importes en revisión: contracargos que Payway informó dentro del rango (código 1507, estado contracargo).
        # Se usa la fecha en que llegan, no la de la venta: el contracargo llega semanas o meses después de vender.
        wcc, pcc = "substr(fecha_pres,1,10) BETWEEN ? AND ?", [d, h]
        if canal:  # mismo canal que el resto del tablero: por la venta de la orden
            wcc += " AND " + _cond_canal("contracargos.orden_resuelta", canal)
            pcc.extend(_par_canal(canal))
        # venta por canal del rango (sin el filtro de canal), para el gráfico
        por_canal = _rows(con, """SELECT IFNULL(vc.canal, 'Sin canal') canal, ROUND(SUM(IFNULL(c.importeCobrado,0)),2) venta,
                COUNT(DISTINCT c.op_key) operaciones
                FROM conciliacion c LEFT JOIN (SELECT orderIdgral, MAX(canal) canal FROM ventas_plusmar GROUP BY orderIdgral) vc
                  ON vc.orderIdgral = c.orderIdgral
                WHERE c.fecha_base BETWEEN ? AND ? GROUP BY 1 ORDER BY venta DESC""", (d, h))
        # v37: los reintegros por disputa ganada (estado 'pagado') no son valores en revisión
        rc = con.execute(f"SELECT COUNT(*), ROUND(SUM(importe),2) FROM contracargos WHERE {wcc} AND LOWER(IFNULL(estado,'')) <> 'pagado'", pcc).fetchone()
    tot.pop("en_revision_tmp", None)
    tot["en_revision"] = rc[1] or 0
    tot["en_revision_casos"] = rc[0] or 0
    vb = tot["venta_bruta"] or 0
    pw = tot["importe_payway"] or 0
    # v31 (pedido del contador): diferencia neta = Importe Payway - Venta bruta, justificada por estado de conciliación
    # (la suma de las justificaciones da exacto la diferencia neta) y el Importe Payway abierto por estado de pago.
    tot["diferencia_neta"] = round(pw - vb, 2)
    tot["diferencia"] = tot["diferencia_neta"]  # compatibilidad (informe y alertas)
    justif = []
    for x in por_motivo:
        imp = round((x["importe_payway"] or 0) - (x["importe_cobrado"] or 0), 2)
        if abs(imp) >= 0.005:
            m = x["motivo"]
            texto = MOTIVO_TEXTO.get(m) or JUSTIFICACION.get(m, m or "Sin estado")
            if m == "SIN_DATOS_PAYWAY" and config.BINES_SIN_PAYWAY:
                texto += " (" + ", ".join(sorted(set(config.BINES_SIN_PAYWAY.values()))) + ")"
            justif.append({"estado": m if m in JUSTIFICACION else MOTIVO_ESTADO.get(m), "motivo": m, "concepto": texto, "importe": imp,
                           "operaciones": x["operaciones"], "explicado": m in MOTIVOS_EXPLICADOS,
                           "fechas": otras_fechas.get(m, [])})
    justif.sort(key=lambda j: (j["explicado"], -abs(j["importe"])))
    tot["justificacion"] = justif
    tot["justificacion_suma"] = round(sum(j["importe"] for j in justif), 2)
    tot["diferencia_explicada"] = round(sum(j["importe"] for j in justif if j["explicado"]), 2)
    tot["diferencia_a_analizar"] = round(tot["diferencia_neta"] - tot["diferencia_explicada"], 2)
    tot["cobrado"] = round(tot["cobrado"] or 0, 2)
    tot["pendiente"] = round(tot["pendiente"] or 0, 2)
    tot["payway_otros"] = round(pw - tot["cobrado"] - tot["pendiente"], 2)
    tot["payway_otros_detalle"] = [{"estado": x["estado"] or "(sin dato)", "importe": x["importe_payway"]} for x in por_pago
                                   if x["estado"] not in ("Pagado", "Pendiente de pago") and abs(x["importe_payway"] or 0) >= 0.005]
    # % conciliado sobre importes en valor absoluto: las devoluciones no achican la base, nunca supera el 100 %
    base = tot.pop("base_abs", 0) or 0
    tot["conciliado_abs"] = tot.get("conciliado_abs") or 0
    tot["pct_conciliado"] = round(tot["conciliado_abs"] / base * 100, 2) if base else None
    tot["pct_operaciones_conciliadas"] = round(tot["ops_conciliadas"] / tot["operaciones"] * 100, 2) if tot["operaciones"] else None
    # v31: lo cobrado es parte del Importe Payway (no de la venta, que puede ser menor por devoluciones)
    tot["pct_cobrado"] = round((tot["cobrado"] or 0) / pw * 100, 2) if pw else None
    tot["pct_pendiente"] = round((tot["pendiente"] or 0) / pw * 100, 2) if pw else None
    return {"desde": d, "hasta": h, "totales": tot, "por_estado": por_estado, "por_pago": por_pago,
            "por_ticket": por_ticket, "buckets": buckets, "diario": diario, "cobros": cobros, "plazo": plazo,
            "por_canal": por_canal}


def _motivo_ok(m):
    if m in (None, ""):
        return None
    if not re.fullmatch(r"[A-Za-z_]{2,30}", m):
        raise HTTPException(400, "Motivo inválido")
    return m


# v31: Payway - venta de la operación, en su primera fila (las demás quedan vacías): la columna suma exacto el total
DIF_OP = ("CASE WHEN ROW_NUMBER() OVER (PARTITION BY op_key ORDER BY Boletos, id_conciliacion) = 1 "
          "THEN ROUND(SUM(IFNULL(importe_payway,0)) OVER (PARTITION BY op_key) - SUM(IFNULL(importeCobrado,0)) OVER (PARTITION BY op_key), 2) END")


@app.get("/api/detalle")
def detalle(desde: Optional[str] = None, hasta: Optional[str] = None, estado: Optional[str] = None,
            estado_pago: Optional[str] = None, tipo: Optional[str] = None, ticket: Optional[str] = None,
            bucket: Optional[str] = None, q: Optional[str] = None, pagina: int = 1, por_pagina: int = 50,
            canal: Optional[str] = None, motivo: Optional[str] = None, u: dict = Depends(usuario_actual)):
    por_pagina = max(10, min(por_pagina, 200))
    pagina = max(1, pagina)
    w, p, d, h = _filtros(desde, hasta, estado, estado_pago, tipo, q, ticket, bucket, canal, _motivo_ok(motivo))
    cols = [c for c in DETALLE_COLS if not (c == "mailTitular" and u["rol"] == "consulta")]
    with db.conexion() as con:
        tt = con.execute(f"""SELECT COUNT(*) filas, COUNT(DISTINCT op_key) operaciones,
                ROUND(SUM(IFNULL(importeCobrado,0)),2) cobrado, ROUND(SUM(IFNULL(importe_payway,0)),2) payway
                FROM conciliacion WHERE {w}""", p).fetchone()
        totales = {"filas": tt[0], "operaciones": tt[1], "cobrado": tt[2] or 0.0, "payway": tt[3] or 0.0,
                   "diferencia": round((tt[3] or 0) - (tt[2] or 0), 2)}
        # v35: comercio_asignado_por_marca viene con valor solo cuando Payway todavía no informó la venta
        filas = _rows(con, f"""SELECT * FROM (
                  SELECT {",".join('"' + c + '"' for c in cols)}, {db.comercio_asignado_sql("conciliacion")} AS comercio_asignado_por_marca,
                         {DIF_OP} AS dif_operacion
                  FROM conciliacion WHERE {w})
                ORDER BY fecha_base DESC, orderIdgral, tipo_operacion, Boletos LIMIT ? OFFSET ?""",
                      p + [por_pagina, (pagina - 1) * por_pagina])
    return {"total": tt[0], "pagina": pagina, "por_pagina": por_pagina, "filas": filas, "totales": totales}


@app.get("/api/historial/{hist_key:path}")
def historial_item(hist_key: str, u: dict = Depends(usuario_actual)):
    with db.conexion() as con:
        return _rows(con, "SELECT * FROM conciliacion_historial WHERE hist_key=? ORDER BY id DESC LIMIT 100", (hist_key,))


@app.get("/api/cambios")
def cambios(desde: Optional[str] = None, hasta: Optional[str] = None, campo: Optional[str] = None,
            u: dict = Depends(usuario_actual)):
    d, h = _rango(desde, hasta)
    w, p = ["substr(detectado_en,1,10) BETWEEN ? AND ?"], [d, h]
    if campo:
        w.append("campo=?"); p.append(campo)
    with db.conexion() as con:
        filas = _rows(con, f"SELECT * FROM conciliacion_historial WHERE {' AND '.join(w)} ORDER BY id DESC LIMIT 1000", p)
        resumen = _rows(con, f"""SELECT campo, valor_anterior, valor_nuevo, COUNT(*) cantidad FROM conciliacion_historial
                WHERE {' AND '.join(w)} GROUP BY 1,2,3 ORDER BY 4 DESC LIMIT 50""", p)
    return {"desde": d, "hasta": h, "resumen": resumen, "filas": filas}


@app.get("/api/liquidaciones")
def liquidaciones(desde: Optional[str] = None, hasta: Optional[str] = None,
                  u: dict = Depends(requiere("admin", "supervisor"))):
    d, h = _rango(desde, hasta)
    with db.conexion() as con:
        filas = _rows(con, "SELECT * FROM liquidaciones WHERE fecha_liquidacion BETWEEN ? AND ? "
                           "ORDER BY fecha_liquidacion DESC, nro_liq DESC", (d, h))
    keys = ["pagado", "bruto", "neto", "costo_cuoemi", "iva", "ret_iva", "iibb", "percepciones", "cargos",
            "impret", "imp_db_cr", "total_descuentos"]
    tot = {k: round(sum(f[k] or 0 for f in filas), 2) for k in keys}
    tot["liquidaciones"] = len(filas)
    tot["sin_cierre"] = sum(1 for f in filas if f["dif_cierre"] is not None and abs(f["dif_cierre"]) >= 0.01)
    tot["ted"] = round(tot["total_descuentos"] / tot["pagado"] * 100, 3) if tot["pagado"] else None
    return {"desde": d, "hasta": h, "totales": tot, "filas": filas}


# v48 (pedido de Rodrigo, 25/11/2026): la exportación sale por defecto con las columnas esenciales que marcó (más
# formaPago, que tenía que aclarar a mano); "columnas=todas" saca las de siempre.
EXPORT_ESENCIALES = ["id_conciliacion", "fecha_base", "fechaVenta", "tipo_operacion", "orderIdgral", "localizador", "Boletos",
                     "formaPago", "NroTarj", "autTarj", "cuponTarj", "importeOrig", "importeServiceCharge", "importeDescuento",
                     "importeRecargo", "importeCobrado", "fecha_compra_payway", "tarjeta_payway", "autorizacion_payway",
                     "comprobante_payway", "importe_payway", "fecha_estimada_pago", "fecha_de_pago", "estado_conciliacion",
                     "estado_payway", "estado_pago", "diferencia_importe"]


@app.get("/api/exportar")
def exportar(req: Request, desde: Optional[str] = None, hasta: Optional[str] = None, estado: Optional[str] = None,
             estado_pago: Optional[str] = None, tipo: Optional[str] = None, ticket: Optional[str] = None,
             bucket: Optional[str] = None, q: Optional[str] = None, canal: Optional[str] = None, motivo: Optional[str] = None,
             columnas: Optional[str] = None, u: dict = Depends(requiere("admin", "supervisor"))):
    w, p, d, h = _filtros(desde, hasta, estado, estado_pago, tipo, q, ticket, bucket, canal, _motivo_ok(motivo))
    COLS = DETALLE_COLS if columnas == "todas" else EXPORT_ESENCIALES
    with db.conexion() as con:
        filas = con.execute(f"""SELECT * FROM (SELECT {",".join('"' + c + '"' for c in COLS)}, {DIF_OP} AS dif_operacion
                FROM conciliacion WHERE {w}) ORDER BY fecha_base, orderIdgral, tipo_operacion, Boletos LIMIT 100000""", p).fetchall()
    buf = io.StringIO()
    wr = csv.writer(buf, delimiter=";")
    cabecera = [c for c in COLS] + ["payway_menos_venta_operacion"]
    wr.writerow(cabecera)
    i_ticket = COLS.index("estadoTicket") if "estadoTicket" in COLS else None
    i_cob, i_pw = COLS.index("importeCobrado"), COLS.index("importe_payway")
    t_cob = t_pw = 0.0
    for r in filas:
        t_cob += float(r[i_cob] or 0)
        t_pw += float(r[i_pw] or 0)
        fila = [security.celda_csv(v) for v in r]
        if i_ticket is not None:
            fila[i_ticket] = etiqueta_visible(fila[i_ticket])
        wr.writerow(fila)
    # v31: fila de totales al final (venta, Payway y Payway - venta de todo lo exportado)
    tot = [""] * len(cabecera)
    tot[0] = f"TOTAL ({len(filas)} renglones)"
    tot[i_cob], tot[i_pw] = security.celda_csv(round(t_cob, 2)), security.celda_csv(round(t_pw, 2))
    tot[-1] = security.celda_csv(round(t_pw - t_cob, 2))
    wr.writerow(tot)
    auditar(u["usuario"], _ip(req), "exportar", f"{d}..{h} filas={len(filas)} columnas={'todas' if columnas == 'todas' else 'esenciales'}")
    data = "\ufeff" + buf.getvalue()
    return StreamingResponse(iter([data]), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="conciliacion_{d}_{h}.csv"'})


# ---------------------------------------------------------------- asistente
class AsistenteIn(BaseModel):
    mensajes: list


@app.post("/api/asistente")
def asistente(body: AsistenteIn, req: Request, u: dict = Depends(usuario_actual)):
    from . import asistente as ast
    if not ast.limite_ok(u["usuario"]):
        raise HTTPException(429, f"Llegaste al límite de {config.ASISTENTE_LIMITE_HORA} consultas por hora.")
    ultima = next((str(m.get("texto", "")) for m in reversed(body.mensajes) if m.get("rol") != "asistente"), "")
    auditar(u["usuario"], _ip(req), "asistente", ultima[:300])
    try:
        return ast.responder(body.mensajes, u)
    except RuntimeError as e:
        raise HTTPException(503, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    except urllib.error.HTTPError as e:
        raise HTTPException(502, f"El servicio de IA respondió con error {e.code}. Probá de nuevo en un momento.")
    except Exception:
        raise HTTPException(502, "No se pudo consultar al asistente. Probá de nuevo en un momento.")


# ---------------------------------------------------------------- sincronizacion
_sync_thread = {"t": None}


@app.get("/api/corridas")
def corridas(u: dict = Depends(usuario_actual)):
    with db.conexion() as con:
        filas = _rows(con, "SELECT * FROM corridas ORDER BY id DESC LIMIT 60")
    t = _sync_thread["t"]
    # también cuenta una corrida del timer (otro proceso) que siga en curso desde hace menos de una hora
    hace_1h = (datetime.now() - timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S")
    timer = any(f["estado"] == "en_curso" and (f["inicio"] or "") >= hace_1h for f in filas[:3])
    return {"en_curso": bool(t and t.is_alive()) or timer, "filas": filas}


@app.post("/api/sincronizar")
def sincronizar(req: Request, modo: str = "rapida", u: dict = Depends(requiere("admin"))):
    if modo not in ("rapida", "completa"):
        modo = "rapida"
    t = _sync_thread["t"]
    if t and t.is_alive():
        raise HTTPException(409, "Ya hay una sincronización en curso")

    def run():
        try:
            sync.ejecutar(disparada_por=f"web:{u['usuario']}", modo=modo)
        except Exception:
            pass

    th = threading.Thread(target=run, daemon=True)
    th.start()
    _sync_thread["t"] = th
    auditar(u["usuario"], _ip(req), "sincronizar", modo)
    return {"ok": True}


# ---------------------------------------------------------------- usuarios (solo admin)
class UsuarioIn(BaseModel):
    usuario: str
    nombre: str = ""
    rol: str
    password: str


class UsuarioUpd(BaseModel):
    nombre: Optional[str] = None
    rol: Optional[str] = None
    activo: Optional[bool] = None
    password: Optional[str] = None


@app.get("/api/usuarios")
def usuarios(u: dict = Depends(requiere("admin"))):
    with db.conexion() as con:
        return _rows(con, "SELECT id, usuario, nombre, rol, activo, creado_en, ultimo_login FROM usuarios ORDER BY usuario")


@app.post("/api/usuarios")
def crear_usuario(body: UsuarioIn, req: Request, u: dict = Depends(requiere("admin"))):
    nombre_u = body.usuario.strip().lower()
    if not nombre_u.replace(".", "").replace("_", "").isalnum() or len(nombre_u) < 3:
        raise HTTPException(400, "Usuario inválido (letras, números, punto o guion bajo)")
    if body.rol not in security.ROLES or (body.rol == "externo" and not config.MOD_COMMANDER):
        raise HTTPException(400, "Nivel inválido")
    if not security.password_valida(body.password):
        raise HTTPException(400, "La contraseña debe tener al menos 10 caracteres, con letras y números")
    with db.conexion() as con:
        if con.execute("SELECT 1 FROM usuarios WHERE usuario=?", (nombre_u,)).fetchone():
            raise HTTPException(409, "Ese usuario ya existe")
        con.execute("INSERT INTO usuarios (usuario, nombre, rol, hash, activo, creado_en) VALUES (?,?,?,?,1,?)",
                    (nombre_u, body.nombre.strip(), body.rol, security.hash_password(body.password),
                     datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
    auditar(u["usuario"], _ip(req), "usuario_creado", f"{nombre_u} ({body.rol})")
    return {"ok": True}


@app.patch("/api/usuarios/{uid}")
def editar_usuario(uid: int, body: UsuarioUpd, req: Request, u: dict = Depends(requiere("admin"))):
    sets, p = [], []
    if body.nombre is not None:
        sets.append("nombre=?"); p.append(body.nombre.strip())
    if body.rol is not None:
        if body.rol not in security.ROLES or (body.rol == "externo" and not config.MOD_COMMANDER):
            raise HTTPException(400, "Nivel inválido")
        sets.append("rol=?"); p.append(body.rol)
    if body.activo is not None:
        sets.append("activo=?"); p.append(1 if body.activo else 0)
    if body.password:
        if not security.password_valida(body.password):
            raise HTTPException(400, "La contraseña debe tener al menos 10 caracteres, con letras y números")
        sets.append("hash=?"); p.append(security.hash_password(body.password))
    if not sets:
        return {"ok": True}
    with db.conexion() as con:
        obj = con.execute("SELECT usuario FROM usuarios WHERE id=?", (uid,)).fetchone()
        if not obj:
            raise HTTPException(404, "No existe")
        if obj["usuario"] == u["usuario"] and (body.activo is False or (body.rol and body.rol != "admin")):
            raise HTTPException(400, "No podés quitarte a vos mismo el acceso de administrador")
        con.execute(f"UPDATE usuarios SET {', '.join(sets)} WHERE id=?", p + [uid])
    auditar(u["usuario"], _ip(req), "usuario_editado", f"id={uid} {','.join(s.split('=')[0] for s in sets)}")
    return {"ok": True}


@app.get("/api/auditoria")
def auditoria(u: dict = Depends(requiere("admin"))):
    with db.conexion() as con:
        return _rows(con, "SELECT * FROM auditoria ORDER BY id DESC LIMIT 300")


from .extras import router as extras_router  # noqa: E402
app.include_router(extras_router)
from .contact import router as contact_router  # noqa: E402  v37: revisión para Contact Center
app.include_router(contact_router)
if config.MOD_DESGLOSE:  # v28: desglose impositivo (solo instancias con ESTABLECIMIENTOS en el .env)
    from .desglose import router as desglose_router  # noqa: E402
    app.include_router(desglose_router)
if config.MOD_COMMANDER:  # v40: conciliación de venta contra el Commander (solo PLUSMAR)
    from .commander import router as commander_router  # noqa: E402
    app.include_router(commander_router)
if config.MOD_VENTAS:  # v27: sin venta completa, los endpoints de Resto, Control y Medios no existen
    from .ventas import router as ventas_router  # noqa: E402
    app.include_router(ventas_router)


# ---------------------------------------------------------------- front (SPA)
@app.get("/{ruta:path}", include_in_schema=False)
def spa(ruta: str):
    if ruta.startswith("api/"):
        raise HTTPException(404)
    f = (DIST / ruta).resolve()
    if ruta and f.is_file() and str(f).startswith(str(DIST.resolve())):
        return FileResponse(f)
    idx = DIST / "index.html"
    if idx.exists():
        return FileResponse(idx, headers={"Cache-Control": "no-store"})
    return JSONResponse({"detail": "Front no compilado"}, status_code=404)
