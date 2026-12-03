"""Administracion por consola.
  python -m app.cli crear-usuario <usuario> <rol> "<Nombre>"   (pide la contraseña sin mostrarla)
  python -m app.cli reset-password <usuario>
"""
import getpass
import sys
from datetime import datetime

from . import db, security


def _pedir_pw():
    while True:
        a = getpass.getpass("Contraseña (10+ caracteres, letras y números): ")
        b = getpass.getpass("Repetir: ")
        if a != b:
            print("No coinciden."); continue
        if not security.password_valida(a):
            print("No cumple el mínimo."); continue
        return a


def main():
    db.init_db()
    if len(sys.argv) < 3:
        print(__doc__); sys.exit(1)
    cmd, usuario = sys.argv[1], sys.argv[2].strip().lower()
    with db.conexion() as con:
        if cmd == "crear-usuario":
            rol = sys.argv[3] if len(sys.argv) > 3 else "admin"
            nombre = sys.argv[4] if len(sys.argv) > 4 else usuario
            if rol not in security.ROLES:
                print("Rol inválido:", security.ROLES); sys.exit(1)
            if con.execute("SELECT 1 FROM usuarios WHERE usuario=?", (usuario,)).fetchone():
                print("Ya existe."); sys.exit(1)
            con.execute("INSERT INTO usuarios (usuario, nombre, rol, hash, activo, creado_en) VALUES (?,?,?,?,1,?)",
                        (usuario, nombre, rol, security.hash_password(_pedir_pw()),
                         datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
            print("Usuario creado:", usuario, rol)
        elif cmd == "reset-password":
            r = con.execute("UPDATE usuarios SET hash=?, activo=1 WHERE usuario=?",
                            (security.hash_password(_pedir_pw()), usuario))
            print("OK" if r.rowcount else "No existe")
        else:
            print(__doc__); sys.exit(1)


if __name__ == "__main__":
    main()
