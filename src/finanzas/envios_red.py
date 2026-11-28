"""Envíos de un instrumento (bitcoin) a una billetera propia. Cantidades siempre Decimal.

El envío no es una venta: solo la comisión de red resta de la posición (ver posicion.py), igual
que una venta sin ingreso. `enviado` es lo que sale del exchange (incluye la comisión).
"""

import sqlite3
from datetime import date
from decimal import Decimal

from finanzas import grupos, posicion
from finanzas.compras import _decimal

_SELECT = """
SELECT e.*, i.nombre AS instrumento, g.nombre AS grupo
FROM envios_red e
JOIN instrumentos i ON i.id = e.instrumento_id
JOIN grupos g ON g.id = e.grupo_id
"""


def _a_dict(fila: sqlite3.Row) -> dict:
    enviado, comision = Decimal(fila["enviado"]), Decimal(fila["comision"])
    return {
        "id": fila["id"],
        "instrumento_id": fila["instrumento_id"],
        "instrumento": fila["instrumento"],
        "grupo_id": fila["grupo_id"],
        "grupo": fila["grupo"],
        "fecha": date.fromisoformat(fila["fecha"]),
        "enviado": enviado,
        "comision": comision,
        "recibido": enviado - comision,
        "direccion": fila["direccion"],
    }


def anadir(
    conn: sqlite3.Connection,
    instrumento_id: int,
    fecha: date,
    enviado,
    comision,
    direccion: str = "",
    grupo_id: int | None = None,
) -> int:
    """Inserta un envío y devuelve su id.

    Lanza ValueError/TypeError si los datos no son válidos (la comisión no puede superar lo
    enviado) o si la comisión dejaría la posición en negativo. Si se rechaza, no se guarda nada.
    """
    if not isinstance(fecha, date):
        raise TypeError("fecha: usa datetime.date")
    enviado = _decimal(enviado, "enviado")
    comision = _decimal(comision, "comision", permitir_cero=True)
    if comision > enviado:
        raise ValueError("comision: no puede ser mayor que lo enviado")
    if grupo_id is None:
        grupo_id = grupos.por_defecto(conn)
    cur = conn.execute(
        "INSERT INTO envios_red (instrumento_id, grupo_id, fecha, enviado, comision, direccion)"
        " VALUES (?,?,?,?,?,?)",
        (instrumento_id, grupo_id, fecha.isoformat(), str(enviado), str(comision), direccion),
    )
    try:
        posicion.calcular(conn, instrumento_id, grupo_id)
    except ValueError:
        conn.rollback()
        raise
    conn.commit()
    return cur.lastrowid


def borrar(conn: sqlite3.Connection, id: int) -> bool:
    """Borra por id. Devuelve True si existía."""
    cur = conn.execute("DELETE FROM envios_red WHERE id = ?", (id,))
    conn.commit()
    return cur.rowcount == 1


def listar(
    conn: sqlite3.Connection, instrumento_id: int | None = None, grupo_id: int | None = None
) -> list[dict]:
    """Los envíos con el nombre del instrumento y del grupo, por fecha. Opcionalmente solo los
    de un instrumento y/o un grupo."""
    filas = conn.execute(
        _SELECT + " WHERE (:i IS NULL OR e.instrumento_id = :i) AND (:g IS NULL OR e.grupo_id = :g)"
        " ORDER BY e.fecha, e.id",
        {"i": instrumento_id, "g": grupo_id},
    ).fetchall()
    return [_a_dict(f) for f in filas]


def total_comisiones(conn: sqlite3.Connection, instrumento_id: int | None = None) -> Decimal:
    """Suma de las comisiones de red pagadas (en la unidad del instrumento)."""
    return sum((e["comision"] for e in listar(conn, instrumento_id)), Decimal(0))
