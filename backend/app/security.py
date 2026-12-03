"""Contrasenas (PBKDF2-SHA256, stdlib), sesiones JWT en cookie httpOnly y control de intentos de login."""
import hashlib
import re
import hmac
import secrets
import time
from datetime import datetime, timedelta, timezone

import jwt

from . import config

ROLES = ("admin", "supervisor", "consulta", "externo")
# v40: "externo" = usuario de la empresa (ej. el administrativo de Plusmar). Solo existe para la conciliación de venta
# contra el Commander: ve ese módulo y comenta. Todo lo demás le está cerrado en main_deps.usuario_actual.
RUTAS_EXTERNO = ("/api/auth/", "/api/commander/")
COOKIE = "cp_session"
_ITER = 310_000


def hash_password(pw: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), _ITER)
    return f"pbkdf2_sha256${_ITER}${salt}${dk.hex()}"


def verify_password(pw: str, stored: str) -> bool:
    try:
        _, it, salt, h = stored.split("$")
        dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), int(it))
        return hmac.compare_digest(dk.hex(), h)
    except Exception:
        return False


def password_valida(pw: str) -> bool:
    return (len(pw) >= 10 and any(c.isdigit() for c in pw) and any(c.isalpha() for c in pw))


def crear_token(usuario: str, rol: str) -> str:
    if not config.JWT_SECRET or len(config.JWT_SECRET) < 32:
        raise RuntimeError("JWT_SECRET no configurado (minimo 32 caracteres) en .env")
    now = datetime.now(timezone.utc)
    payload = {"sub": usuario, "rol": rol, "iat": now, "exp": now + timedelta(hours=config.SESSION_HORAS)}
    return jwt.encode(payload, config.JWT_SECRET, algorithm="HS256")


def leer_token(token: str):
    try:
        return jwt.decode(token, config.JWT_SECRET, algorithms=["HS256"])
    except Exception:
        return None


# Limite de intentos por IP: 8 intentos en 10 minutos
_intentos: dict = {}


def ip_bloqueada(ip: str) -> bool:
    ahora = time.time()
    lista = [t for t in _intentos.get(ip, []) if ahora - t < 600]
    _intentos[ip] = lista
    return len(lista) >= 8


def registrar_fallo(ip: str):
    _intentos.setdefault(ip, []).append(time.time())


def limpiar_ip(ip: str):
    _intentos.pop(ip, None)


# v24: celdas seguras para CSV/Excel (inyección de fórmulas, OWASP "CSV Injection").
# Un texto que empieza con = + - @ TAB o CR se exporta con un apóstrofo adelante, para que Excel lo muestre como
# texto y nunca lo ejecute como fórmula. Los números (también los negativos) no se tocan.
_NUMERO = re.compile(r"^-?\d+([.,]\d+)?$")


def celda_csv(v):
    if v is None:
        return ""
    if isinstance(v, float):
        return str(v).replace(".", ",")
    if isinstance(v, int):
        return v
    s = str(v)
    if s[:1] in ("=", "+", "-", "@", "\t", "\r") and not _NUMERO.match(s):
        return "'" + s
    return s
