"""Dependencias compartidas: usuario de la sesión, permisos y auditoría."""
from datetime import datetime

from fastapi import Depends, HTTPException, Request

from . import db, security


def ip_de(req: Request) -> str:
    return (req.headers.get("x-real-ip") or (req.client.host if req.client else "")).strip()


def auditar(usuario, ip, accion, detalle=""):
    with db.conexion() as con:
        con.execute("INSERT INTO auditoria (fecha, usuario, ip, accion, detalle) VALUES (?,?,?,?,?)",
                    (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), usuario, ip, accion, detalle[:500]))


def usuario_actual(req: Request) -> dict:
    tok = req.cookies.get(security.COOKIE)
    data = security.leer_token(tok) if tok else None
    if not data:
        raise HTTPException(401, "Sesión vencida o inexistente")
    with db.conexion() as con:
        u = con.execute("SELECT usuario, nombre, rol, activo FROM usuarios WHERE usuario=?", (data["sub"],)).fetchone()
    if not u or not u["activo"]:
        raise HTTPException(401, "Usuario inactivo")
    if req.method in ("POST", "PATCH", "PUT", "DELETE") and req.headers.get("x-cp") != "1":
        raise HTTPException(403, "Solicitud no permitida")
    # v40: un usuario externo solo llega a su módulo (y a /api/config, que le devuelve lo mínimo). Se corta acá, en la
    # dependencia que usan todos los endpoints, así un endpoint nuevo queda cerrado para él aunque nadie se acuerde.
    if u["rol"] == "externo" and not (req.url.path.startswith(security.RUTAS_EXTERNO) or req.url.path == "/api/config"):
        raise HTTPException(403, "Tu usuario no tiene acceso a esta sección")
    return dict(u)


def requiere(*roles):
    def dep(u: dict = Depends(usuario_actual)):
        if u["rol"] not in roles:
            raise HTTPException(403, "Tu nivel de acceso no permite esta acción")
        return u
    return dep


