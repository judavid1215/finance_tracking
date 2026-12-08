"""Crea el usuario de la web o le cambia la contraseña (cierra todas sus sesiones abiertas).

    python crear_usuario.py [usuario]

Es también la recuperación de la contraseña: hay que tener acceso a esta máquina (la Raspberry).
"""

import getpass
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))  # para poder importar "finanzas"

from finanzas import acceso, db  # noqa: E402

RUTA_DB = Path(os.environ.get("FINANZAS_DB") or Path(__file__).parent / "data" / "finanzas.sqlite3")


def main() -> int:
    usuario = sys.argv[1] if len(sys.argv) > 1 else input("Usuario: ")
    password = getpass.getpass(f"Contraseña (mínimo {acceso.MIN_PASSWORD} caracteres): ")
    if password != getpass.getpass("Repite la contraseña: "):
        print("Las contraseñas no coinciden")
        return 1
    conn = db.conectar(RUTA_DB)
    try:
        creado = acceso.guardar_usuario(conn, usuario, password)
    except ValueError as e:
        print(e)
        return 1
    finally:
        conn.close()
    estado = "creado" if creado else "actualizado (sesiones cerradas)"
    print(f"Usuario '{usuario.strip()}' {estado}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
