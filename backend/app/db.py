"""Base propia SQLite: estado actual, historial de cambios, liquidaciones, corridas, usuarios y auditoria."""
import contextvars
import re
import sqlite3
from contextlib import contextmanager
from . import config

# Columnas exactas que devuelve sp_conciliacion_dinamica_2 en modo detalle
SP_COLS = """id_conciliacion empresa nro_comercio id fechaVenta estadoTicket comercio formaPago NroTarj autTarj
cuponTarj orderIdgral localizador detallePago importeCobrado importeOrig importeDescuento importeServiceCharge
importeRecargo Origen Destino cuotas mailTitular Boletos tidVenta id_payway fecha_compra_payway tarjeta_payway
autorizacion_payway comprobante_payway importe_payway fecha_estimada_pago fecha_de_pago estado_payway estado_pago
Pagado nro_liq lote costo_cuoemi retiva_cuo1 retiva_cuo2 imp_serv iva1_xlj iva2_xlj cargo_pex retiva_pex1
retiva_pex2 retiva_d1 retiva_d2 retiva_esp ret_ingbru ret_ingbru2 ret_ingbru3 ret_ingbru4 ret_ingbru5 ret_ingbru6
ali_ingbru ali_ingbru2 ali_ingbru3 ali_ingbru4 ali_ingbru5 ali_ingbru6 percep_ba cf_exento_iva impret impneto
imp_db_cr tarjeta_bin tarjeta_ult4 tarjeta_marca estado_conciliacion regla_match cant_candidatos diferencia_importe
diferencia_dias dias_cobro fecha_presentacion fecha_liquidacion importe_bruto_payway arancel iva_arancel nro_cuota
plan_cuotas moneda motivo_contracargo fecha_contracargo importe_acreditado fecha_acreditacion fecha_proceso
origen_payway tipo_operacion es_fila_operacion es_fila_liquidacion bucket_cobro dif_cierre_liq""".split()

NUM_COLS = set("""id importeCobrado importeOrig importeDescuento importeServiceCharge importeRecargo cuotas id_payway
importe_payway Pagado costo_cuoemi retiva_cuo1 retiva_cuo2 imp_serv iva1_xlj iva2_xlj cargo_pex retiva_pex1 retiva_pex2
retiva_d1 retiva_d2 retiva_esp ret_ingbru ret_ingbru2 ret_ingbru3 ret_ingbru4 ret_ingbru5 ret_ingbru6 ali_ingbru
ali_ingbru2 ali_ingbru3 ali_ingbru4 ali_ingbru5 ali_ingbru6 percep_ba cf_exento_iva impret impneto imp_db_cr
cant_candidatos diferencia_importe diferencia_dias dias_cobro importe_bruto_payway arancel iva_arancel nro_cuota
importe_acreditado es_fila_operacion es_fila_liquidacion bucket_cobro dif_cierre_liq""".split())

# Campos que van una sola vez por operacion y una sola vez por liquidacion
OP_FIELDS = ["importe_payway", "diferencia_importe"]
LIQ_FIELDS = ["Pagado", "importe_bruto_payway", "costo_cuoemi", "retiva_cuo1", "retiva_cuo2", "imp_serv",
              "iva1_xlj", "iva2_xlj", "cargo_pex", "retiva_pex1", "retiva_pex2", "retiva_d1", "retiva_d2",
              "retiva_esp", "ret_ingbru", "ret_ingbru2", "ret_ingbru3", "ret_ingbru4", "ret_ingbru5", "ret_ingbru6",
              "percep_ba", "cf_exento_iva", "impret", "impneto", "imp_db_cr", "dif_cierre_liq"]


def _col_def(c):
    t = "REAL" if c in NUM_COLS else "TEXT"
    return f'"{c}" {t}' + (" PRIMARY KEY" if c == "id_conciliacion" else "")


SCHEMA = f"""
CREATE TABLE IF NOT EXISTS conciliacion_todo (
  {", ".join(_col_def(c) for c in SP_COLS)},
  fecha_base TEXT, hist_key TEXT, op_key TEXT, cargado_en TEXT
);
CREATE INDEX IF NOT EXISTS ix_conc_fecha ON conciliacion_todo(fecha_base);
CREATE INDEX IF NOT EXISTS ix_conc_estado ON conciliacion_todo(estado_conciliacion);
CREATE INDEX IF NOT EXISTS ix_conc_orden_boleto ON conciliacion_todo(orderIdgral, Boletos);
-- v32: tarjetas de prueba (las diferencias que generan se muestran como "Pruebas de test", no se analizan)
CREATE TABLE IF NOT EXISTS operaciones_prueba (
  id INTEGER PRIMARY KEY AUTOINCREMENT, tarjeta TEXT UNIQUE NOT NULL, nota TEXT, creado_por TEXT, creado_en TEXT
);
CREATE INDEX IF NOT EXISTS ix_conc_pago ON conciliacion_todo(estado_pago);
CREATE INDEX IF NOT EXISTS ix_conc_order ON conciliacion_todo(orderIdgral);
CREATE INDEX IF NOT EXISTS ix_conc_loc ON conciliacion_todo(localizador);
CREATE INDEX IF NOT EXISTS ix_conc_liq ON conciliacion_todo(nro_liq);
CREATE INDEX IF NOT EXISTS ix_conc_pagofecha ON conciliacion_todo(fecha_de_pago);

CREATE TABLE IF NOT EXISTS conciliacion_stage (
  {", ".join(_col_def(c).replace(" PRIMARY KEY", "") for c in SP_COLS)},
  fecha_base TEXT, hist_key TEXT, op_key TEXT, cargado_en TEXT
);
CREATE INDEX IF NOT EXISTS ix_stage_id ON conciliacion_stage(id_conciliacion);
CREATE INDEX IF NOT EXISTS ix_stage_hist ON conciliacion_stage(hist_key);
CREATE INDEX IF NOT EXISTS ix_conc_hist ON conciliacion_todo(hist_key, fecha_base);

CREATE TABLE IF NOT EXISTS conciliacion_historial (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  detectado_en TEXT NOT NULL, hist_key TEXT NOT NULL, orderIdgral TEXT, localizador TEXT, Boletos TEXT,
  tipo_operacion TEXT, campo TEXT NOT NULL, valor_anterior TEXT, valor_nuevo TEXT, corrida_id INTEGER
);
CREATE INDEX IF NOT EXISTS ix_hist_fecha ON conciliacion_historial(detectado_en);
CREATE INDEX IF NOT EXISTS ix_hist_order ON conciliacion_historial(orderIdgral);

CREATE TABLE IF NOT EXISTS liquidaciones (
  nro_liq TEXT PRIMARY KEY, fecha_liquidacion TEXT, fecha_de_pago TEXT, nro_comercio TEXT,
  pagado REAL, bruto REAL, neto REAL, costo_cuoemi REAL, iva REAL, ret_iva REAL, iibb REAL, percepciones REAL,
  cargos REAL, impret REAL, imp_db_cr REAL, total_descuentos REAL, dif_cierre REAL, cant_operaciones INTEGER,
  actualizado_en TEXT
);
CREATE INDEX IF NOT EXISTS ix_liq_fecha ON liquidaciones(fecha_liquidacion);

-- v28: liquidaciones de Payway leídas directo por establecimiento (sp_liquidaciones_payway), con el desglose
-- del resumen mensual. Una fila por fila de Pagos_Payway: la sincronización borra la ventana y la vuelve a cargar.
CREATE TABLE IF NOT EXISTS liquidaciones_payway (
  id INTEGER PRIMARY KEY AUTOINCREMENT, nro_comercio TEXT, nro_liq TEXT, fecha_presentacion TEXT, fecha_pago TEXT,
  tipoliq TEXT, moneda TEXT, bruto REAL, arancel REAL, iva_arancel REAL, costo_financiero REAL, iva_costo_financiero REAL,
  cargo_ecommerce REAL, iva_cargo_ecommerce REAL, cargo_pex REAL, imp_serv REAL, iva1_xlj REAL, iva2_xlj REAL,
  cargo_x_liq REAL, iva_cargo_x_liq REAL, ret_iva_especial REAL, ret_iva REAL, ret_ganancias REAL,
  ret_iibb_1 REAL, jurisdiccion_iibb_1 TEXT, alicuota_iibb_1 REAL, ret_iibb_2 REAL, alicuota_iibb_2 REAL,
  ret_iibb_3 REAL, alicuota_iibb_3 REAL, ret_iibb_sirtac REAL, alicuota_iibb_sirtac TEXT, ret_iibb_5 REAL, ret_iibb_6 REAL,
  percep_iibb_bsas REAL, percep_iibb_agip REAL, ret_iibb_agip REAL, imp_ley_25413 REAL, ret_sellos REAL, neto REAL,
  base_exenta_iva REAL, base_cf_no_reduce_iva REAL, otros_descuentos REAL, actualizado_en TEXT
);
CREATE INDEX IF NOT EXISTS ix_lp_pago ON liquidaciones_payway(fecha_pago);
CREATE INDEX IF NOT EXISTS ix_lp_comercio ON liquidaciones_payway(nro_comercio, fecha_pago);

-- v29: detalle por operación de Liquidadas_Payway (sp_liquidaciones_payway_detalle), agrupado por liquidación,
-- tasa de arancel, plan (1 pago / cuotas) y código de IVA del costo financiero (I 21 %, - 10,5 %, E exento)
CREATE TABLE IF NOT EXISTS liquidaciones_payway_det (
  id INTEGER PRIMARY KEY AUTOINCREMENT, nro_comercio TEXT, nro_liq TEXT, fecha_presentacion TEXT, fecha_pago TEXT,
  tasa_arancel REAL, plan TEXT, codigo_iva_cf TEXT, operaciones INTEGER, arancel REAL, costo_financiero REAL,
  iva_105_por_operacion REAL, importe REAL, actualizado_en TEXT
);
CREATE INDEX IF NOT EXISTS ix_lpd_pago ON liquidaciones_payway_det(fecha_pago);
CREATE INDEX IF NOT EXISTS ix_lpd_liq ON liquidaciones_payway_det(nro_comercio, nro_liq, fecha_pago);

CREATE TABLE IF NOT EXISTS corridas (
  id INTEGER PRIMARY KEY AUTOINCREMENT, inicio TEXT, fin TEXT, desde TEXT, hasta TEXT, estado TEXT,
  filas INTEGER, tramos INTEGER, cambios INTEGER, liquidaciones INTEGER, liq_sin_cierre INTEGER,
  segundos REAL, mensaje TEXT, disparada_por TEXT
);

CREATE TABLE IF NOT EXISTS usuarios (
  id INTEGER PRIMARY KEY AUTOINCREMENT, usuario TEXT UNIQUE NOT NULL, nombre TEXT, rol TEXT NOT NULL,
  hash TEXT NOT NULL, activo INTEGER NOT NULL DEFAULT 1, creado_en TEXT, ultimo_login TEXT, intentos_fallidos INTEGER DEFAULT 0,
  bloqueado_hasta TEXT
);

CREATE TABLE IF NOT EXISTS casos (
  id INTEGER PRIMARY KEY AUTOINCREMENT, case_key TEXT UNIQUE NOT NULL, orderIdgral TEXT, tipo_operacion TEXT,
  localizador TEXT, motivo TEXT, estado TEXT NOT NULL DEFAULT 'Pendiente', responsable TEXT, importe REAL,
  creado_en TEXT, creado_por TEXT, actualizado_en TEXT
);
CREATE TABLE IF NOT EXISTS casos_notas (
  id INTEGER PRIMARY KEY AUTOINCREMENT, caso_id INTEGER NOT NULL, fecha TEXT, usuario TEXT, estado TEXT, texto TEXT
);
CREATE INDEX IF NOT EXISTS ix_notas_caso ON casos_notas(caso_id);
CREATE TABLE IF NOT EXISTS contact_envios (
  id INTEGER PRIMARY KEY AUTOINCREMENT, fecha TEXT, usuario TEXT, destinatarios TEXT, asunto TEXT, texto TEXT,
  operaciones INTEGER, ops TEXT
);
CREATE TABLE IF NOT EXISTS config (clave TEXT PRIMARY KEY, valor TEXT);
-- v41: Conciliación Commander (venta de Plusmar contra los reportes del Commander), por período elegido por el
-- administrativo (el mismo que exportó del Commander). Reportes por período, empresa y agencia (volver a subirlo lo
-- reemplaza); cada "Conciliar" guarda su resultado (historial); los comentarios van atados al boleto, no al período.
-- (Las tablas cmd_* de la v40 quedan sin uso.)
CREATE TABLE IF NOT EXISTS comm_reportes (
  id INTEGER PRIMARY KEY AUTOINCREMENT, desde TEXT NOT NULL, hasta TEXT NOT NULL, empresa TEXT NOT NULL, agencia TEXT NOT NULL,
  canal TEXT NOT NULL, nro TEXT, ref TEXT, fecha_cierre TEXT, archivo TEXT, hoja TEXT, lineas_esperadas INTEGER,
  lineas INTEGER DEFAULT 0, total_pie REAL, total_lineas REAL, pasajes REAL, tasas REAL, emisiones_pie INTEGER,
  devoluciones_pie INTEGER, desde_lineas TEXT, hasta_lineas TEXT, estado TEXT NOT NULL DEFAULT 'cargando',
  cargado_por TEXT, cargado_en TEXT
);
CREATE INDEX IF NOT EXISTS ix_commrep_p ON comm_reportes(desde, hasta, estado);
CREATE TABLE IF NOT EXISTS comm_lineas (
  id INTEGER PRIMARY KEY AUTOINCREMENT, reporte_id INTEGER NOT NULL, seccion TEXT NOT NULL, concepto TEXT NOT NULL,
  forma TEXT, medio TEXT, boleto TEXT NOT NULL, doc TEXT, importe REAL, a_caja REAL NOT NULL, iva REAL, tipo TEXT,
  tran TEXT, total REAL, ent TEXT, numero TEXT, fecha TEXT, desc_especial INTEGER, remitido INTEGER
);
CREATE INDEX IF NOT EXISTS ix_commlin_rep ON comm_lineas(reporte_id);
CREATE INDEX IF NOT EXISTS ix_commlin_bol ON comm_lineas(boleto);
CREATE TABLE IF NOT EXISTS comm_conciliaciones (
  id INTEGER PRIMARY KEY AUTOINCREMENT, desde TEXT NOT NULL, hasta TEXT NOT NULL, fecha TEXT NOT NULL, usuario TEXT,
  nombre TEXT, firma_reportes TEXT, firma_base TEXT, reportes INTEGER, commander REAL, base REAL, diferencia_neta REAL,
  explicado REAL, boletos INTEGER, conciliados INTEGER, con_diferencia INTEGER, tasa_commander REAL, tasa_base REAL,
  base_hasta TEXT
);
CREATE INDEX IF NOT EXISTS ix_commconc_p ON comm_conciliaciones(desde, hasta, id);
CREATE TABLE IF NOT EXISTS comm_resultados (
  conc_id INTEGER NOT NULL, empresa TEXT, boleto TEXT, tipo TEXT, canal TEXT, canal_base TEXT, canal_commander TEXT,
  fecha TEXT, medio TEXT, a_caja REAL, importe_orig REAL, descuento REAL, dif REAL, estado TEXT, n_commander INTEGER,
  n_base INTEGER, orden TEXT, localizador TEXT
);
CREATE INDEX IF NOT EXISTS ix_commres_c ON comm_resultados(conc_id, estado);
CREATE TABLE IF NOT EXISTS comm_hilos (
  id INTEGER PRIMARY KEY AUTOINCREMENT, empresa TEXT NOT NULL, boleto TEXT NOT NULL, tipo TEXT NOT NULL,
  estado TEXT NOT NULL DEFAULT 'abierto', resuelto_por TEXT, creado_en TEXT, creado_por TEXT, actualizado_en TEXT,
  UNIQUE(empresa, boleto, tipo)
);
CREATE TABLE IF NOT EXISTS comm_comentarios (
  id INTEGER PRIMARY KEY AUTOINCREMENT, hilo_id INTEGER NOT NULL, fecha TEXT, usuario TEXT, nombre TEXT, rol TEXT, texto TEXT
);
CREATE INDEX IF NOT EXISTS ix_commcom_hilo ON comm_comentarios(hilo_id);
-- v44: resumen de cada conciliación del Commander por empresa (pool) y canal. Se guarda siempre (es liviano): trazabilidad
-- y estadísticas aunque el detalle y los reportes se borren por antigüedad.
CREATE TABLE IF NOT EXISTS comm_estadisticas (
  conc_id INTEGER NOT NULL, desde TEXT, hasta TEXT, fecha TEXT, usuario TEXT, nombre TEXT, reglas TEXT,
  empresa TEXT, canal TEXT, movimientos INTEGER, boletos INTEGER, conciliados INTEGER, anulados INTEGER,
  con_diferencia INTEGER, commander REAL, base REAL, diferencia_neta REAL, explicado REAL, a_analizar REAL,
  PRIMARY KEY (conc_id, empresa, canal)
);
CREATE INDEX IF NOT EXISTS ix_commest_f ON comm_estadisticas(fecha);
CREATE TABLE IF NOT EXISTS tasas_pactadas (familia TEXT PRIMARY KEY, comision REAL, tolerancia REAL DEFAULT 0.05, actualizado_en TEXT);
CREATE TABLE IF NOT EXISTS banco_movimientos (
  id INTEGER PRIMARY KEY AUTOINCREMENT, fecha TEXT NOT NULL, importe REAL NOT NULL, descripcion TEXT, archivo TEXT,
  cargado_en TEXT, cargado_por TEXT
);
CREATE INDEX IF NOT EXISTS ix_banco_fecha ON banco_movimientos(fecha);

CREATE TABLE IF NOT EXISTS ventas_plusmar_todo (
  idUnicoAmph TEXT PRIMARY KEY, idVenta INTEGER, idTicket TEXT, fechaVenta TEXT, fecha_base TEXT, estadoTicket TEXT,
  formaPago TEXT, detallePago TEXT, comercio TEXT, localizador TEXT, orderIdgral TEXT, NroTarj TEXT, autTarj TEXT,
  cuponTarj TEXT, tid TEXT, moneda TEXT, idAgencia TEXT, clasificacion TEXT, devuelto TEXT, anulado TEXT, contracargo TEXT,
  importeTarj REAL, idBoleto INTEGER, boleto TEXT, idTransportista INTEGER, importeCobrado REAL, importeOrig REAL,
  importeDescuento REAL, importeRecargoTc REAL, importeImpuestos REAL, importeServiceCharge REAL, importePercepAfip REAL,
  denOrigen TEXT, denDestino TEXT, fechaServicio TEXT, butaca TEXT, calidad TEXT, servicio TEXT, internacional TEXT,
  medio TEXT, cargado_en TEXT, entroPor TEXT, entroPorDescripcion TEXT, canal TEXT
);
CREATE INDEX IF NOT EXISTS ix_vp_fecha ON ventas_plusmar_todo(fecha_base);
CREATE INDEX IF NOT EXISTS ix_vp_medio ON ventas_plusmar_todo(medio);
CREATE INDEX IF NOT EXISTS ix_vp_order ON ventas_plusmar_todo(orderIdgral);
CREATE TABLE IF NOT EXISTS ventas_plusmar_stage AS SELECT * FROM ventas_plusmar_todo WHERE 0;
CREATE TABLE IF NOT EXISTS medios_venta (
  medio TEXT PRIMARY KEY, comercio TEXT, formaPago TEXT, conciliado INTEGER NOT NULL DEFAULT 0,
  primera_vez TEXT, actualizado_en TEXT, actualizado_por TEXT
);
CREATE TABLE IF NOT EXISTS transportistas_plusmar (
  idTransportista INTEGER PRIMARY KEY, primera_vez TEXT, ultima_vez TEXT
);

CREATE TABLE IF NOT EXISTS contracargos (
  id_Presentadas INTEGER PRIMARY KEY, fecha_pres TEXT, fecha_compra TEXT, fecha_pago TEXT, importe REAL, establecimiento TEXT,
  estado TEXT, api_status TEXT, tid TEXT, autorizacion TEXT, nro_comprobante TEXT, nro_lote TEXT, cant_cuotas TEXT, tarjeta TEXT,
  orderIdgral TEXT, orden_resuelta TEXT, localizador TEXT, cruce TEXT, primera_vez TEXT, cargado_en TEXT
);
CREATE INDEX IF NOT EXISTS ix_cc_compra ON contracargos(fecha_compra);
CREATE INDEX IF NOT EXISTS ix_cc_pres ON contracargos(fecha_pres);
CREATE INDEX IF NOT EXISTS ix_cc_orden ON contracargos(orden_resuelta);

CREATE TABLE IF NOT EXISTS auditoria (
  id INTEGER PRIMARY KEY AUTOINCREMENT, fecha TEXT, usuario TEXT, ip TEXT, accion TEXT, detalle TEXT
);
"""


# v23: alcance por usuario. "plusmar" = solo los medios prendidos en el switch (lo que ven los usuarios de PLUSMAR,
# los mails y los procesos de fondo). "completa" = todo, también los medios apagados (solo Admin). La fija el
# middleware de main.py por cada pedido; por defecto es "plusmar", así nada sale completo por error.
VISTA = contextvars.ContextVar("cp_vista", default="plusmar")

# Vistas temporales de la conexión: en SQLite el esquema temp se busca antes que main, así que en vista completa
# "ventas_plusmar" y "conciliacion" apuntan a las tablas completas sin tocar ninguna consulta de los módulos.
VISTAS_COMPLETAS = """
CREATE TEMP VIEW ventas_plusmar AS SELECT * FROM main.ventas_plusmar_todo;
CREATE TEMP VIEW conciliacion AS SELECT * FROM main.conciliacion_todo;
"""


# v27: selector de número de comercio. El middleware de main.py lo fija por pedido (cookie cp_comercio, validada:
# solo dígitos o "sin"). Con un comercio elegido, connect() crea vistas temporales "conciliacion" y "liquidaciones"
# filtradas por nro_comercio: igual que la vista completa, ningún módulo cambia sus consultas. La sincronización,
# los timers y los mails nunca lo usan (por defecto None = todos los comercios).
COMERCIO = contextvars.ContextVar("cp_comercio", default=None)
SIN_COMERCIO = "sin"


def comercio_valido(v):
    v = (v or "").strip()
    if v == SIN_COMERCIO or re.fullmatch(r"[0-9]{1,20}", v):
        return v
    return None


def comercio_asignado_sql(alias=""):
    """v35: comercio que le toca a una venta sin número de comercio (Payway todavía no la informó), según su tarjeta:
    primero por cómo empieza el número (config.COMERCIO_BINES) y, si no tiene número, por el nombre del medio de pago
    (config.COMERCIO_MARCAS). Los valores ya vienen validados (solo dígitos, letras y espacios). NULL si la fila ya
    tiene el comercio que informó Payway, si su tarjeta no está configurada o si no hay nada configurado."""
    a = f"{alias}." if alias else ""
    if not (config.COMERCIO_BINES or config.COMERCIO_MARCAS):
        return "NULL"
    # v48 (caso VoyenBus orden 1005979268): una devolución sin número de tarjeta usa la tarjeta de la venta de la misma
    # orden y boleto, para que el par quede en el mismo comercio. Necesita alias (subconsulta correlacionada sobre la
    # tabla base); sin alias se comporta como la v35. No guarda nada ni cambia importes.
    if alias:
        nt = (f"COALESCE(NULLIF(TRIM({a}NroTarj),''), CASE WHEN {a}tipo_operacion = 'Devolucion' THEN "
              f"(SELECT x.NroTarj FROM main.conciliacion_todo x WHERE x.orderIdgral = {a}orderIdgral AND x.Boletos = {a}Boletos "
              f"AND x.tipo_operacion = 'Venta' AND IFNULL(TRIM(x.NroTarj),'') <> '' LIMIT 1) END)")
    else:
        nt = f"{a}NroTarj"
    casos = [f"WHEN {nt} LIKE '{p}%' THEN '{c}'" for p, c in config.COMERCIO_BINES]
    # el nombre solo vale si la venta no trae número de tarjeta: con número manda el prefijo (aunque no esté configurado)
    sin_nro = f"IFNULL(TRIM({nt}),'') = ''" if config.COMERCIO_BINES else "1=1"
    casos += [f"WHEN {sin_nro} AND UPPER(IFNULL({a}detallePago,'')) LIKE '%{t}%' THEN '{c}'" for t, c in config.COMERCIO_MARCAS]
    return f"(CASE WHEN {a}nro_comercio IS NOT NULL THEN NULL {' '.join(casos)} END)"


def comercio_efectivo_sql(alias=""):
    """v35: el comercio con el que se muestra y se filtra una fila: el que informó Payway o, si no hay, el asignado
    por marca de tarjeta. Sin COMERCIO_BINES ni COMERCIO_MARCAS es exactamente nro_comercio (igual que la v34)."""
    a = f"{alias}." if alias else ""
    if not (config.COMERCIO_BINES or config.COMERCIO_MARCAS):
        return f"{a}nro_comercio"
    return f"COALESCE({a}nro_comercio, {comercio_asignado_sql(alias)})"


def _vistas_comercio(comercio, completa):
    base = "main.conciliacion_todo" if completa else "main.conciliacion"
    # el valor ya está validado (solo dígitos o "sin"): no hay forma de inyectar SQL
    cond = "nro_comercio IS NULL" if comercio == SIN_COMERCIO else f"nro_comercio = '{comercio}'"
    # v35: la conciliación filtra por el comercio efectivo (el de Payway o el asignado por marca de tarjeta);
    # las liquidaciones siempre traen el comercio de Payway y siguen filtrando por nro_comercio
    ef = comercio_efectivo_sql("t0")
    cond_conc = f"{ef} IS NULL" if comercio == SIN_COMERCIO else f"{ef} = '{comercio}'"
    return (("DROP VIEW IF EXISTS temp.conciliacion;\n" if completa else "")
            + f"CREATE TEMP VIEW conciliacion AS SELECT t0.* FROM {base} t0 WHERE {cond_conc};\n"
            + f"CREATE TEMP VIEW liquidaciones AS SELECT * FROM main.liquidaciones WHERE {cond};\n"
            + f"CREATE TEMP VIEW liquidaciones_payway AS SELECT * FROM main.liquidaciones_payway WHERE {cond};\n"
            + f"CREATE TEMP VIEW liquidaciones_payway_det AS SELECT * FROM main.liquidaciones_payway_det WHERE {cond};\n")


def connect():
    config.SQLITE_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(config.SQLITE_PATH), timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA foreign_keys=ON")
    completa = VISTA.get() == "completa"
    if completa:
        con.executescript(VISTAS_COMPLETAS)
    comercio = comercio_valido(COMERCIO.get())
    if comercio:
        con.executescript(_vistas_comercio(comercio, completa))
    return con


@contextmanager
def vista_plusmar():
    """Fuerza el alcance del cliente (mails y vistas previas de mails), aunque el pedido venga de un Admin en vista
    completa. v27: también saca el filtro de comercio, así el mail siempre sale con todos los comercios."""
    tok = VISTA.set("plusmar")
    tok_c = COMERCIO.set(None)
    try:
        yield
    finally:
        COMERCIO.reset(tok_c)
        VISTA.reset(tok)


@contextmanager
def sin_comercio():
    """Procesos que escriben (sincronización): nunca con el filtro de comercio."""
    tok = COMERCIO.set(None)
    try:
        yield
    finally:
        COMERCIO.reset(tok)


@contextmanager
def conexion():
    con = connect()
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


VENTAS_COLS = """idVenta idTicket fechaVenta estadoTicket formaPago detallePago comercio localizador orderIdgral NroTarj
autTarj cuponTarj tid moneda idAgencia clasificacion devuelto anulado contracargo importeTarj idBoleto boleto idUnicoAmph
idTransportista importeCobrado importeOrig importeDescuento importeRecargoTc importeImpuestos importeServiceCharge
importePercepAfip denOrigen denDestino fechaServicio butaca calidad servicio internacional entroPor entroPorDescripcion""".split()
VENTAS_NUM = set("idVenta importeTarj idBoleto idTransportista importeCobrado importeOrig importeDescuento importeRecargoTc "
                 "importeImpuestos importeServiceCharge importePercepAfip".split())


def _migrar(con):
    cols = {r[1] for r in con.execute("PRAGMA table_info(corridas)")}
    if "ventas" not in cols:
        con.execute("ALTER TABLE corridas ADD COLUMN ventas INTEGER")
    if "mensaje_ventas" not in cols:
        con.execute("ALTER TABLE corridas ADD COLUMN mensaje_ventas TEXT")
    if "modo" not in cols:
        con.execute("ALTER TABLE corridas ADD COLUMN modo TEXT")
    tcols = {r[1] for r in con.execute("PRAGMA table_info(transportistas_plusmar)")}
    if "estado" not in tcols:
        # los transportistas ya detectados y validados contra AMPHORA quedan aprobados; los nuevos entran pendientes
        con.execute("ALTER TABLE transportistas_plusmar ADD COLUMN estado TEXT NOT NULL DEFAULT 'pendiente'")
        con.execute("ALTER TABLE transportistas_plusmar ADD COLUMN revisado_por TEXT")
        con.execute("ALTER TABLE transportistas_plusmar ADD COLUMN revisado_en TEXT")
        con.execute("ALTER TABLE transportistas_plusmar ADD COLUMN avisado INTEGER NOT NULL DEFAULT 0")
        con.execute("UPDATE transportistas_plusmar SET estado='aprobado', revisado_por='validacion AMPHORA', avisado=1 "
                    "WHERE idTransportista IN (169, 181, 187, 413)")
    mcols = {r[1] for r in con.execute("PRAGMA table_info(medios_venta)")}
    if "cobertura" not in mcols:
        con.execute("ALTER TABLE medios_venta ADD COLUMN cobertura REAL")
    # v37: quien resolvio el caso (no siempre es quien respondio: ej. Contact Center consulta y decide PLUSMAR)
    # v45: de dónde vino cada reporte del Commander ('excel' o 'base'); los viejos son de Excel
    rcols = {r[1] for r in con.execute("PRAGMA table_info(comm_reportes)")}
    if rcols and "origen" not in rcols:
        con.execute("ALTER TABLE comm_reportes ADD COLUMN origen TEXT DEFAULT 'excel'")
    ccols = {r[1] for r in con.execute("PRAGMA table_info(casos)")}
    if "resuelto_por" not in ccols:
        con.execute("ALTER TABLE casos ADD COLUMN resuelto_por TEXT")


VISTAS = """
DROP VIEW IF EXISTS main.ventas_plusmar;
CREATE VIEW main.ventas_plusmar AS
  SELECT v.* FROM ventas_plusmar_todo v
  WHERE NOT EXISTS (SELECT 1 FROM medios_venta m WHERE m.medio = v.medio AND m.visible = 0);
DROP VIEW IF EXISTS main.conciliacion;
CREATE VIEW main.conciliacion AS
  SELECT c.* FROM conciliacion_todo c
  WHERE c.orderIdgral IS NULL OR NOT EXISTS (
    SELECT 1 FROM ventas_plusmar_todo v JOIN medios_venta m ON m.medio = v.medio AND m.visible = 0
    WHERE v.orderIdgral = c.orderIdgral);
"""


def _renombrar_tablas(con):
    """Las tablas completas pasan a llamarse *_todo; con el nombre original quedan vistas que ocultan los medios apagados."""
    for viejo in ("conciliacion", "ventas_plusmar"):
        r = con.execute("SELECT type FROM sqlite_master WHERE name = ?", (viejo,)).fetchone()
        nuevo = con.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (viejo + "_todo",)).fetchone()
        if r and r[0] == "table" and not nuevo:
            con.execute(f"ALTER TABLE {viejo} RENAME TO {viejo}_todo")


def _traducir_formas_pago(con):
    """v25: aplica sync.NOMBRES_FORMA_PAGO a lo ya guardado (venta, conciliación y switch de medios), conservando la
    marca de cada medio (prendido/apagado, se concilia/resto, quién lo cambió). Se puede correr varias veces."""
    from .sync import NOMBRES_FORMA_PAGO
    for viejo, nuevo in NOMBRES_FORMA_PAGO.items():
        for (forma,) in con.execute("SELECT DISTINCT formaPago FROM medios_venta WHERE lower(trim(formaPago)) = ?", (viejo,)).fetchall():
            for (medio,) in con.execute("SELECT medio FROM medios_venta WHERE formaPago = ?", (forma,)).fetchall():
                m_nuevo = medio.replace(f" · {forma}", f" · {nuevo}", 1)
                if m_nuevo != medio:
                    con.execute("DELETE FROM medios_venta WHERE medio = ?", (m_nuevo,))
                    con.execute("UPDATE medios_venta SET medio = ?, formaPago = ? WHERE medio = ?", (m_nuevo, nuevo, medio))
                    con.execute("UPDATE ventas_plusmar_todo SET medio = ? WHERE medio = ?", (m_nuevo, medio))
        con.execute("UPDATE ventas_plusmar_todo SET formaPago = ? WHERE lower(trim(formaPago)) = ?", (nuevo, viejo))
        con.execute("UPDATE conciliacion_todo SET formaPago = ? WHERE lower(trim(formaPago)) = ?", (nuevo, viejo))
        con.execute("UPDATE medios_venta SET formaPago = ? WHERE lower(trim(formaPago)) = ?", (nuevo, viejo))


def init_db():
    with vista_plusmar(), conexion() as con:
        _renombrar_tablas(con)
        con.executescript(SCHEMA)
        _migrar(con)
        mcols = {r[1] for r in con.execute("PRAGMA table_info(medios_venta)")}
        if "visible" not in mcols:
            con.execute("ALTER TABLE medios_venta ADD COLUMN visible INTEGER NOT NULL DEFAULT 1")
            con.execute("ALTER TABLE medios_venta ADD COLUMN visible_por TEXT")
            con.execute("ALTER TABLE medios_venta ADD COLUMN visible_en TEXT")
        vcols = {r[1] for r in con.execute("PRAGMA table_info(ventas_plusmar_todo)")}
        if "canal" not in vcols:
            # canal de venta (unibus.agencias.entroPor): columnas al final, en el mismo orden que el esquema nuevo
            for c in ("entroPor", "entroPorDescripcion", "canal"):
                if c not in vcols:
                    con.execute(f"ALTER TABLE ventas_plusmar_todo ADD COLUMN {c} TEXT")
            con.execute("DROP TABLE IF EXISTS ventas_plusmar_stage")
            con.execute("CREATE TABLE ventas_plusmar_stage AS SELECT * FROM ventas_plusmar_todo WHERE 0")
        con.execute("CREATE INDEX IF NOT EXISTS ix_vp_canal ON ventas_plusmar_todo(canal)")
        # v22: Ticket Online (s_tol, m_tol) pasa a Canales UNIBUS, también en la venta guardada fuera de la ventana de 180 días
        con.execute("UPDATE ventas_plusmar_todo SET canal = 'Canales UNIBUS' WHERE canal = 'Ticket Online'")
        _traducir_formas_pago(con)
        con.executescript(VISTAS)


# v28: columnas exactas que devuelve sp_liquidaciones_payway (en ese orden)
DESGLOSE_COLS = [
    "nro_comercio", "nro_liq", "fecha_presentacion", "fecha_pago", "tipoliq", "moneda", "bruto", "arancel", "iva_arancel",
    "costo_financiero", "iva_costo_financiero", "cargo_ecommerce", "iva_cargo_ecommerce", "cargo_pex", "imp_serv", "iva1_xlj",
    "iva2_xlj", "cargo_x_liq", "iva_cargo_x_liq", "ret_iva_especial", "ret_iva", "ret_ganancias", "ret_iibb_1",
    "jurisdiccion_iibb_1", "alicuota_iibb_1", "ret_iibb_2", "alicuota_iibb_2", "ret_iibb_3", "alicuota_iibb_3",
    "ret_iibb_sirtac", "alicuota_iibb_sirtac", "ret_iibb_5", "ret_iibb_6", "percep_iibb_bsas", "percep_iibb_agip",
    "ret_iibb_agip", "imp_ley_25413", "ret_sellos", "neto", "base_exenta_iva", "base_cf_no_reduce_iva", "otros_descuentos",
]

# v29: columnas exactas que devuelve sp_liquidaciones_payway_detalle (en ese orden)
DESGLOSE_DET_COLS = [
    "nro_comercio", "nro_liq", "fecha_presentacion", "fecha_pago", "tasa_arancel", "plan", "codigo_iva_cf", "operaciones",
    "arancel", "costo_financiero", "iva_105_por_operacion", "importe",
]
