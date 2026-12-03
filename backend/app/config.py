"""Configuracion: se lee del .env de cada instancia (/opt/conciliador-<empresa>/.env), nunca del codigo.

v27: un solo codigo para todas las empresas. Lo propio de cada una se prende o apaga desde su .env.
Los valores por defecto reproducen exactamente el comportamiento de la v26 de PLUSMAR."""
import re
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[2]
ENV_FILE = Path(os.environ.get("CP_ENV_FILE", BASE_DIR / ".env"))


def _load_env(path: Path) -> dict:
    data = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            data[k.strip()] = v.strip().strip('"').strip("'")
    return data


_env = _load_env(ENV_FILE)


def get(key: str, default=None):
    return os.environ.get(key, _env.get(key, default))


DB_HOST = get("DB_HOST", "10.1.10.119")
DB_PORT = int(get("DB_PORT", "3306"))
DB_USER = get("DB_USER", "conciliador_ro")
DB_PASS = get("DB_PASS", "")
DB_NAME = get("DB_NAME", "unibus_payway")
SP_NAME = get("SP_NAME", "sp_conciliacion_dinamica_2")
EMPRESA = get("EMPRESA", "plusmar")
VENTANA_DIAS = int(get("VENTANA_DIAS", "180"))
RAPIDA_DIAS = int(get("RAPIDA_DIAS", "7"))
TRAMO_DIAS = int(get("TRAMO_DIAS", "30"))
TOL_IMPORTE = float(get("TOL_IMPORTE", "1.00"))
TOL_DIAS = int(get("TOL_DIAS", "3"))
# v38: días que se le dan a Payway para presentar una venta. Medido en PLUSMAR (16/11/2026, 35.745 ventas): presenta el
# 94,7 % hasta el día 3, el 99,1 % hasta el 5 y el 100 % hasta el 6. Una venta sin cobro más nueva que esto es
# "Pendiente de presentación" (explicada); más vieja, "Venta sin cobro" (a analizar). La alerta diaria usa el mismo plazo.
PLAZO_PRESENTACION_DIAS = max(1, min(30, int(get("PLAZO_PRESENTACION_DIAS", "6") or 6)))
# v39: lo mismo para las devoluciones hechas en ventas que Payway todavía no procesó (por defecto, el mismo plazo).
PLAZO_DEVOLUCION_DIAS = max(1, min(60, int(get("PLAZO_DEVOLUCION_DIAS", "") or PLAZO_PRESENTACION_DIAS)))
SQLITE_PATH = Path(get("SQLITE_PATH", str(BASE_DIR / "data" / "conciliador.db")))
JWT_SECRET = get("JWT_SECRET", "")
SESSION_HORAS = int(get("SESSION_HORAS", "8"))
COOKIE_SECURE = get("COOKIE_SECURE", "1") == "1"
LOCK_FILE = Path(get("LOCK_FILE", str(BASE_DIR / "data" / "sync.lock")))
ANTHROPIC_API_KEY = get("ANTHROPIC_API_KEY", "")
ASISTENTE_MODELO = get("ASISTENTE_MODELO", "claude-sonnet-5-5")
ASISTENTE_LIMITE_HORA = int(get("ASISTENTE_LIMITE_HORA", "30"))
SMTP_HOST = get("SMTP_HOST", "")
SMTP_PORT = int(get("SMTP_PORT", "587"))
SMTP_USER = get("SMTP_USER", "")
SMTP_PASS = get("SMTP_PASS", "")
SMTP_FROM = get("SMTP_FROM", "")
URL_PUBLICA = get("URL_PUBLICA", "https://conciliador-plusmar.zyrasite.com")
SP_VENTAS = get("SP_VENTAS", "sp_ventas_plusmar")
SP_CONTRACARGOS = get("SP_CONTRACARGOS", "sp_contracargos_plusmar")
COMERCIO_VENTAS = get("COMERCIO_VENTAS", "PLUSMAR")

# ---------------------------------------------------------------- v27: instancia por empresa
def _si(clave, defecto):
    return str(get(clave, defecto)).strip() in ("1", "true", "si", "sí", "yes")


EMPRESA_NOMBRE = get("EMPRESA_NOMBRE", "PLUSMAR")          # nombre que se muestra en pantallas, mails y asistente
MOD_VENTAS = _si("MOD_VENTAS", "1")                       # venta completa: Resto, Control, Medios de pago, canal, transportistas
MOD_CONTRACARGOS = _si("MOD_CONTRACARGOS", "1")           # valores en revisión informados por Payway
RENOMBRAR_CONTRACARGO = _si("RENOMBRAR_CONTRACARGO", "1") # muestra "Valor en revisión" en lugar de la palabra original
SELECTOR_COMERCIO = _si("SELECTOR_COMERCIO", "0")         # selector de número de comercio en todo el tablero
PUERTO = get("PUERTO", "5070")                            # solo para el manual técnico (el puerto real lo fija el servicio)
HORA_SYNC = get("HORA_SYNC", "04:00")                     # textos de pantallas y manual (los horarios reales los fijan los timers)
TEXTO_RAPIDA = get("TEXTO_RAPIDA", "cada 2 horas de 8 a 20")
HORA_ALERTA = get("HORA_ALERTA", "08:00")
HORA_INFORME_ULTIMO = get("HORA_INFORME_ULTIMO", "21:05")
HORA_INFORME_PRIMERO = get("HORA_INFORME_PRIMERO", "08:35")
# v28: desglose impositivo de las liquidaciones (sp_liquidaciones_payway). Se prende cargando los números de
# establecimiento de la instancia; sin ellos el módulo no existe (PLUSMAR v26 queda igual).
ESTABLECIMIENTOS = ",".join(x.strip() for x in str(get("ESTABLECIMIENTOS", "")).split(",") if x.strip().isdigit())
SP_LIQUIDACIONES = get("SP_LIQUIDACIONES", "sp_liquidaciones_payway")
MOD_DESGLOSE = bool(ESTABLECIMIENTOS)
# Etiqueta visible de cada número de comercio (filtro de tarjeta), ej. "22403448:Visa,84972330:Mastercard"
COMERCIO_ETIQUETAS = {k.strip(): v.strip() for k, _, v in (x.partition(":") for x in str(get("COMERCIO_ETIQUETAS", "")).split(","))
                      if k.strip().isdigit() and v.strip()}
# v35: comercio asignado por marca de tarjeta (definición de Rodrigo, 16/11/2026). Las ventas que Payway todavía no
# informó no traen número de comercio; con estas dos claves se les asigna el que corresponde a su tarjeta.
# Sin ninguna de las dos no hay asignación (igual que la v34). Todo lo que no cumple el formato se descarta
# (los valores van dentro de un SQL): solo dígitos en el comercio y en el prefijo, solo letras, números y espacios
# en el texto.
#  1) COMERCIO_BINES "prefijo:comercio": cómo empieza el número de la tarjeta (NroTarj). Es la regla principal: en
#     PLUSMAR, de 58.059 ventas ya informadas por Payway, el 4 va siempre al comercio de Visa y el 5 y el 2 al de
#     Mastercard, sin excepciones. Ej.: "4:22403448,5:84972330,2:84972330". Gana el prefijo más largo.
#  2) COMERCIO_MARCAS "TEXTO:comercio": respaldo para las ventas sin número de tarjeta; TEXTO se busca dentro del
#     medio de pago (detallePago) sin distinguir mayúsculas, en el orden escrito. Ej.: "VISA:22403448,MASTER:84972330".
COMERCIO_BINES = sorted(((k.strip(), v.strip()) for k, _, v in
                         (x.partition(":") for x in str(get("COMERCIO_BINES", "")).split(","))
                         if re.fullmatch(r"[0-9]{1,8}", k.strip()) and re.fullmatch(r"[0-9]{1,20}", v.strip())),
                        key=lambda kv: -len(kv[0]))
COMERCIO_MARCAS = [(k.strip().upper(), v.strip()) for k, _, v in
                   (x.partition(":") for x in str(get("COMERCIO_MARCAS", "")).split(","))
                   if re.fullmatch(r"[A-Za-z0-9 ]{2,30}", k.strip()) and re.fullmatch(r"[0-9]{1,20}", v.strip())]
# v29: detalle por operación (arancel por tasa, costo financiero por alícuota de IVA) y datos para la imputación
SP_LIQUIDACIONES_DETALLE = get("SP_LIQUIDACIONES_DETALLE", "sp_liquidaciones_payway_detalle")


def _tasas(clave):
    out = set()
    for x in str(get(clave, "")).replace(";", ",").split(","):
        try:
            out.add(f"{float(x.strip().replace('%', '')):.2f}")
        except ValueError:
            pass
    return out


TASAS_DEBITO = _tasas("TASAS_DEBITO")      # tasas de arancel acordadas para débito (ej. 0.80 PLUSMAR, 2.00 VoyenBus)
TASAS_CREDITO = _tasas("TASAS_CREDITO")    # tasas de arancel acordadas para crédito (ej. 1.80 PLUSMAR, 2.80 VoyenBus)
COMERCIO_BANCOS = {k.strip(): v.strip() for k, _, v in (x.partition(":") for x in str(get("COMERCIO_BANCOS", "")).split(","))
                   if k.strip().isdigit() and v.strip()}
CENTRO_COSTO = get("CENTRO_COSTO", "V01")
CENTRO_COSTO_CAMPANA = get("CENTRO_COSTO_CAMPANA", "")
# v32: tarjetas que Payway no informa a esta instancia (sus ventas sin cobro se separan en la justificación), ej.
# BINES_SIN_PAYWAY="650272:CABAL" y MARCAS_SIN_PAYWAY="CABAL" (marca del sistema de ventas, contiene el texto)
BINES_SIN_PAYWAY = {k.strip(): (v.strip() or k.strip()) for k, _, v in (x.partition(":") for x in str(get("BINES_SIN_PAYWAY", "")).split(","))
                    if k.strip().isdigit() and len(k.strip()) == 6}
MARCAS_SIN_PAYWAY = [x.strip().upper() for x in str(get("MARCAS_SIN_PAYWAY", "")).split(",") if x.strip()]
# v40: conciliación de venta Plusmar contra el Commander (reportes "Detalle de Liquidación" que sube Facu cada quincena).
# Se prende con MOD_COMMANDER=1 (solo PLUSMAR). Del lado de nuestra base usa ventas_plusmar_todo (la venta completa que ya
# trae sp_ventas_plusmar todas las noches): no hace falta ningún SP nuevo. Regla de cruce (definida por Mariano, 17/11/2026):
# importeOrig de la base contra la columna "a Caja" del Commander, por empresa, boleto y tipo de movimiento.
MOD_COMMANDER = _si("MOD_COMMANDER", "0")
# v44: días que se guarda el detalle (boleto por boleto) y los renglones de los reportes del Commander. El resumen por
# empresa y canal de cada conciliación (estadísticas) se guarda siempre.
# v45: tabla de la base con los renglones del Commander (cargada por Emanuel). El conciliador la lee con permiso SELECT
# solo sobre esa tabla (GRANT del 20/11/2026). Formato base.tabla; vacío = sin lectura desde la base.
COMMANDER_TABLA_BASE = (lambda v: v if re.fullmatch(r"[A-Za-z0-9_]+\.[A-Za-z0-9_]+", v) else "")(str(get("COMMANDER_TABLA_BASE", "unibus.sittPlusmar")).strip())
# v47: tarjetas que pasan por MODO y no liquida Payway (las liquida su propia procesadora). MODO no informa la marca en
# detallePago, así que se reconocen por el comienzo del número de tarjeta (BIN). Amex: prefijos 34 y 37 (estándar de la
# marca). Cabal: BIN de 6 dígitos verificados por Rodrigo en Decidir (24/11/2026); se suman acá los que aparezcan.
AMEX_PREFIJOS = tuple(p.strip() for p in str(get("AMEX_PREFIJOS", "34,37")).split(",") if p.strip().isdigit())
CABAL_BINES = tuple(p.strip() for p in str(get("CABAL_BINES", "650087,650272")).split(",") if p.strip().isdigit())
# v51: Naranja por MODO (BIN verificado por Facundo en Decidir el 27/11/2026: venta 1063309105, MODO Tarjeta Naranja)
NARANJA_BINES = tuple(p.strip() for p in str(get("NARANJA_BINES", "589562")).split(",") if p.strip().isdigit())
COMMANDER_RETENCION_DIAS = max(30, min(730, int(get("COMMANDER_RETENCION_DIAS", "90") or 90)))


def _pares(clave, defecto, patron_k, patron_v):
    out = []
    for x in str(get(clave, defecto)).split(","):
        k, _, v = x.partition(":")
        if re.fullmatch(patron_k, k.strip()) and re.fullmatch(patron_v, v.strip()):
            out.append((k.strip(), v.strip()))
    return out


# transportista de la base -> código de empresa del Commander
COMMANDER_TRANSPORTISTAS = {int(k): v.upper() for k, v in _pares("COMMANDER_TRANSPORTISTAS", "169:PLU,181:PUL,187:PR7,413:PLP",
                                                                   r"[0-9]{1,6}", r"[A-Za-z0-9]{2,6}")}
# agencia del encabezado del reporte -> canal (común = web de VEB y demás canales de VEB; web y app = de Plusmar)
COMMANDER_AGENCIAS = {k.upper(): v.lower() for k, v in _pares("COMMANDER_AGENCIAS", "U06:comun,VEB:comun,TKO:comun,PLU:web,PLW:web,PPP:app",
                                                              r"[A-Za-z0-9]{2,6}", r"(?i)comun|web|app")}
# canal de una venta de la base según unibus.agencias.entroPor: app = estos códigos; web = códigos que terminan en estos
# sufijos (s_plus, m_plus, s_cond, m_cond, s_jetm); común = todo lo demás (Shop/App Unibus, Sabre, Terminal, agencias...)
COMMANDER_ENTRO_APP = {x.strip().lower() for x in str(get("COMMANDER_ENTRO_APP", "app_plus")).split(",") if x.strip()}
COMMANDER_ENTRO_WEB = {x.strip().lower() for x in str(get("COMMANDER_ENTRO_WEB", "plus,cond,jetm")).split(",") if x.strip()}
# reportes que se esperan cada quincena (los casilleros de la carga)
COMMANDER_ESPERADOS = [(k.upper(), v.lower()) for k, v in _pares(
    "COMMANDER_ESPERADOS", "PLU:comun,PUL:comun,PR7:comun,PLU:web,PUL:web,PLP:web,PR7:web,PLU:app,PUL:app,PR7:app",
    r"[A-Za-z0-9]{2,6}", r"(?i)comun|web|app")]
COMMANDER_RESUELTO_POR = [x.strip() for x in str(get("COMMANDER_RESUELTO_POR", f"{EMPRESA_NOMBRE},Voy en Bus,Otro")).split(",") if x.strip()]

CARPETA = str(BASE_DIR)
SERVICIO = BASE_DIR.name                                  # conciliador-plusmar, conciliador-unibus, ...


def publica():
    """Lo que el front necesita saber de la instancia (sin secretos)."""
    return {"empresa": EMPRESA, "empresa_nombre": EMPRESA_NOMBRE, "mod_ventas": MOD_VENTAS,
            "mod_contracargos": MOD_CONTRACARGOS, "renombrar_contracargo": RENOMBRAR_CONTRACARGO,
            "selector_comercio": SELECTOR_COMERCIO, "mod_desglose": MOD_DESGLOSE, "comercio_etiquetas": COMERCIO_ETIQUETAS,
            "comercio_marcas": [{"texto": t, "comercio": c} for t, c in COMERCIO_MARCAS],
            "comercio_bines": [{"prefijo": p, "comercio": c} for p, c in COMERCIO_BINES],
            "resueltos_por": ["Contact Center", EMPRESA_NOMBRE, "Payway", "Otro"],
            "plazo_presentacion_dias": PLAZO_PRESENTACION_DIAS,
            "plazo_devolucion_dias": PLAZO_DEVOLUCION_DIAS,
            "url": URL_PUBLICA, "carpeta": CARPETA, "servicio": SERVICIO,
            "puerto": PUERTO, "hora_sync": HORA_SYNC, "texto_rapida": TEXTO_RAPIDA, "hora_alerta": HORA_ALERTA,
            "hora_informe_ultimo": HORA_INFORME_ULTIMO, "hora_informe_primero": HORA_INFORME_PRIMERO,
            "ventana_dias": VENTANA_DIAS, "sp": f"{DB_NAME}.{SP_NAME}", "db_host": DB_HOST,
            "sp_liquidaciones": f"{DB_NAME}.{SP_LIQUIDACIONES}", "establecimientos": ESTABLECIMIENTOS,
            "sp_liquidaciones_detalle": f"{DB_NAME}.{SP_LIQUIDACIONES_DETALLE}", "comercio_bancos": COMERCIO_BANCOS,
            "tasas_debito": sorted(TASAS_DEBITO), "tasas_credito": sorted(TASAS_CREDITO), "centro_costo": CENTRO_COSTO,
            "centro_costo_campana": CENTRO_COSTO_CAMPANA, "mod_commander": MOD_COMMANDER, "commander_retencion_dias": COMMANDER_RETENCION_DIAS,
            "commander_tabla_base": COMMANDER_TABLA_BASE,
            "commander_esperados": [{"empresa": e, "canal": c} for e, c in COMMANDER_ESPERADOS],
            "commander_resuelto_por": COMMANDER_RESUELTO_POR, "commander_agencias": COMMANDER_AGENCIAS}
