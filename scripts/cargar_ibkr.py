"""Importa las acciones de Interactive Brokers (Flex Query en CSV).

Uso: python scripts/cargar_ibkr.py --grupo "Nombre"             -> solo revisa, no escribe nada
     python scripts/cargar_ibkr.py --grupo "Nombre" --importar  -> escribe en data/finanzas.sqlite3

El grupo es obligatorio: hay que decir a cuál pertenecen las operaciones (se crea si no existe).
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))  # para poder importar "finanzas"

from finanzas import actualizacion, db, importacion_ibkr  # noqa: E402

RUTA = Path(r"C:\finance_tracking\import_data\IBKR_trade.csv")

# Acciones que no cotizan en EE. UU.: Yahoo las busca con el sufijo de su bolsa.
TICKERS_YAHOO = {"IBE": "IBE.MC"}

ap = argparse.ArgumentParser(description="Importa las acciones de Interactive Brokers.")
ap.add_argument("--grupo", required=True, help="grupo al que pertenecen las operaciones")
ap.add_argument("--importar", action="store_true", help="escribe en la base (sin esto, solo revisa)")
args = ap.parse_args()

importacion_ibkr.importar_csv(
    RUTA,
    grupo=args.grupo,
    tickers_yahoo=TICKERS_YAHOO,
    solo_ver=not args.importar,
)

if args.importar:  # deja los precios al día (histórico desde la primera compra y precio de ahora)
    print("Actualizando precios...")
    conn = db.conectar(importacion_ibkr.RUTA_DB)
    try:
        res = actualizacion.refrescar(conn)
    finally:
        conn.close()
    malos = [f for f in res["historicos"] + res["ahora"]["filas"] if f["estado"] == "error"]
    for f in malos:
        print(f"  {f['nombre']}: {f['mensaje']}")
    print(f"Precios actualizados ({len(malos)} errores).")
