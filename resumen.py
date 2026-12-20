"""Resumen de la cartera por Telegram. Uso:

    python resumen.py diario               (hoy: lo calcula y lo envía)
    python resumen.py semanal              (los últimos 7 días: lo calcula y lo envía)
    python resumen.py mensual              (los últimos 30 días: lo calcula y lo envía)
    python resumen.py semanal --imprimir   (solo lo muestra, sin enviar; igual con mensual)

Sale con código distinto de 0 si algo falla, para que systemd lo registre.
"""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))  # para poder importar "finanzas"

from finanzas import db, resumen, telegram  # noqa: E402

RUTA_DB = Path(os.environ.get("FINANZAS_DB") or Path(__file__).parent / "data" / "finanzas.sqlite3")


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description="Resumen de la cartera por Telegram")
    sub = p.add_subparsers(dest="orden", required=True)
    for orden in ("diario", "semanal", "mensual"):
        s = sub.add_parser(orden)
        s.add_argument("--imprimir", action="store_true", help="mostrarlo sin enviarlo")
    args = p.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")  # la consola de Windows no admite los emojis

    try:
        conn = db.conectar(RUTA_DB)
        try:
            mensaje = resumen.texto(getattr(resumen, args.orden)(conn))
        finally:
            conn.close()
    except (OSError, ValueError) as e:
        print(f"Error: {e}", file=sys.stderr)
        telegram.avisar(f"❌ Resumen {args.orden} fallido: {e}")
        return 1
    print(mensaje)
    if args.imprimir:
        return 0
    if not telegram.avisar(mensaje):
        print("No se envió por Telegram (¿sin configurar o sin red?).", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
