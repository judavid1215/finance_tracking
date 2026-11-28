"""Exporta las operaciones de un instrumento (en un grupo) a un CSV que se puede reimportar.

Formato propio, igual para fondos, ETF, acciones y cripto: una fila por operación, con
separador ',', decimales con punto y fechas AAAA-MM-DD. No lleva el grupo: al reimportar, el
grupo es el que se elige en la web (el nombre del fichero sí lo indica, solo para distinguirlo).

Columnas:
    fecha, instrumento, tipo_instrumento, identificador, ticker_yahoo, divisa,
    operacion (compra | venta | envio_red), cantidad, precio, comision

- compra y venta: cantidad = participaciones; precio y comisión en la divisa del instrumento.
- envio_red: cantidad = lo enviado (incluye la comisión de red); el precio va vacío; la
  comisión está en la unidad del instrumento. La dirección de la billetera no se exporta.
Importar este formato es `importacion_propia`. Un CSV puede tener varios instrumentos (las
acciones se exportan juntas: `exportar_tipo`); las filas de cada uno repiten sus datos.
"""

import csv
import io
import re

from finanzas import compras, envios_red, instrumentos, ventas

COLUMNAS = [
    "fecha",
    "instrumento",
    "tipo_instrumento",
    "identificador",
    "ticker_yahoo",
    "divisa",
    "operacion",
    "cantidad",
    "precio",
    "comision",
]
OPERACIONES = ("compra", "venta", "envio_red")
# Nombre en plural de cada tipo, para el nombre del fichero ("Acciones - Personal.csv")
NOMBRE_TIPO = {
    "Fondo": "Fondos",
    "ETF": "ETFs",
    "Accion": "Acciones",
    "Cripto": "Cripto",
    "Plan_pensiones": "Planes de pensiones",
}


def nombre_fichero(instrumento: str, grupo: str) -> str:
    """'Fidelity MSCI World' + 'Personal' -> 'Fidelity MSCI World - Personal.csv'."""
    limpio = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", f"{instrumento} - {grupo}").strip(" .")
    return f"{limpio}.csv"


def _filas(conn, inst, grupo_id: int) -> list[list[str]]:
    """Las filas del CSV (ya como texto) de un instrumento en un grupo, por fecha."""
    ops = []  # (fecha, orden dentro del día, id, operación, cantidad, precio, comisión)
    for orden, op, lista in (
        (0, "compra", compras.listar(conn, inst["id"], grupo_id)),
        (1, "venta", ventas.listar(conn, inst["id"], grupo_id)),
    ):
        for o in lista:
            ops.append((o["fecha"], orden, o["id"], op, o["participaciones"], o["precio"], o["comision"]))
    for e in envios_red.listar(conn, inst["id"], grupo_id):
        ops.append((e["fecha"], 2, e["id"], "envio_red", e["enviado"], None, e["comision"]))
    ops.sort(key=lambda f: f[:3])
    return [
        [
            fecha.isoformat(),
            inst["nombre"],
            inst["tipo"],
            inst["identificador"] or "",
            inst["ticker_yahoo"] or "",
            inst["divisa"],
            op,
            format(cantidad, "f"),
            "" if precio is None else format(precio, "f"),
            format(comision, "f"),
        ]
        for fecha, _, _, op, cantidad, precio, comision in ops
    ]


def _csv(filas: list[list[str]]) -> str | None:
    if not filas:
        return None
    salida = io.StringIO()
    escritor = csv.writer(salida, lineterminator="\n")
    escritor.writerow(COLUMNAS)
    escritor.writerows(filas)
    return salida.getvalue()


def exportar(conn, instrumento_id: int, grupo_id: int) -> str | None:
    """El CSV (texto) con todas las operaciones del instrumento en el grupo, por fecha.

    Devuelve None si el instrumento no existe o no tiene operaciones en ese grupo.
    """
    inst = instrumentos.obtener(conn, instrumento_id)
    return None if inst is None else _csv(_filas(conn, inst, grupo_id))


def exportar_tipo(conn, grupo_id: int, tipo: str) -> str | None:
    """Un solo CSV con las operaciones de todos los instrumentos de ese tipo en el grupo
    (por instrumento y fecha). Pensado para las acciones, que suelen tener una sola operación.

    Devuelve None si el grupo no tiene operaciones de ese tipo.
    """
    insts = sorted(instrumentos.listar(conn, tipo), key=lambda i: i["nombre"].lower())
    return _csv([f for i in insts for f in _filas(conn, i, grupo_id)])
