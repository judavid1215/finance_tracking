"""Posición actual de un instrumento: participaciones e invertido. Todo en Decimal.

Se usa el coste medio ponderado: una compra suma participaciones e importe; una venta quita
participaciones al mismo precio medio que había (no lo cambia). Las operaciones se recorren
por fecha y, con la misma fecha, primero las compras y luego las ventas.

La comisión de una compra encarece el coste (se suma a lo invertido). La de una venta no
cambia la posición: solo se guarda (servirá para calcular la ganancia realizada).

La comisión de red de un envío a billetera propia (tabla envios_red) se trata como una venta
sin ingreso: quita esas participaciones y su parte del coste, y el coste medio no cambia. Va
después de las compras y ventas del mismo día. El envío en sí no mueve nada.
"""

import sqlite3
from decimal import Decimal

_MOVIMIENTOS = """
SELECT 'compra' AS tipo, 0 AS orden, id, fecha, participaciones, precio, comision
FROM compras WHERE instrumento_id = :id AND (:grupo IS NULL OR grupo_id = :grupo)
UNION ALL
SELECT 'venta', 1, id, fecha, participaciones, precio, comision
FROM ventas WHERE instrumento_id = :id AND (:grupo IS NULL OR grupo_id = :grupo)
UNION ALL
SELECT 'red', 2, id, fecha, comision, '0', '0'
FROM envios_red
WHERE instrumento_id = :id AND (:grupo IS NULL OR grupo_id = :grupo) AND CAST(comision AS REAL) > 0
ORDER BY fecha, orden, id
"""


def _recorrer(conn, instrumento_id, grupo_id):
    """Aplica las operaciones en orden y devuelve, por cada una: (movimiento, participaciones y
    invertido antes de aplicarla, participaciones e invertido después). Es la única forma de
    recorrer las operaciones, para que posición y ganancia realizada nunca difieran."""
    participaciones = Decimal(0)
    invertido = Decimal(0)
    for m in conn.execute(_MOVIMIENTOS, {"id": instrumento_id, "grupo": grupo_id}):
        n = Decimal(m["participaciones"])
        antes = (participaciones, invertido)
        if m["tipo"] == "compra":
            participaciones += n
            invertido += n * Decimal(m["precio"]) + Decimal(m["comision"])
        else:
            if n > participaciones:
                raise ValueError(
                    f"{'venta' if m['tipo'] == 'venta' else 'comisión de red'} {m['id']} "
                    f"({m['fecha']}): "
                    f"solo hay {participaciones} participaciones hasta esa fecha"
                )
            invertido = invertido * (participaciones - n) / participaciones
            participaciones -= n
        yield m, antes, (participaciones, invertido)


def historial(
    conn: sqlite3.Connection, instrumento_id: int, grupo_id: int | None = None
) -> list[tuple[str, Decimal, Decimal]]:
    """Posición tras cada operación: [(fecha AAAA-MM-DD, participaciones, invertido), ...] en
    el orden en que se aplican. Con grupo_id solo cuentan las operaciones de ese grupo.

    Lanza ValueError si en algún momento se vende más de lo que había.
    """
    return [
        (m["fecha"], despues[0], despues[1])
        for m, _, despues in _recorrer(conn, instrumento_id, grupo_id)
    ]


def realizadas(
    conn: sqlite3.Connection, instrumento_id: int, grupo_id: int | None = None
) -> list[dict]:
    """Ganancia realizada de cada venta y de cada comisión de red, con el coste medio que había
    en ese momento: [{"fecha": AAAA-MM-DD, "ingreso", "ganancia"}, ...].

    - Venta: ingreso = participaciones × precio − comisión; ganancia = ingreso − coste de lo
      vendido.
    - Comisión de red: ingreso 0 y ganancia = −coste de lo que sale (una pérdida).

    En la divisa del instrumento. Lanza ValueError si se vende más de lo que había.
    """
    resultado = []
    for m, antes, despues in _recorrer(conn, instrumento_id, grupo_id):
        if m["tipo"] == "compra":
            continue
        coste = antes[1] - despues[1]
        if m["tipo"] == "venta":
            ingreso = Decimal(m["participaciones"]) * Decimal(m["precio"]) - Decimal(m["comision"])
        else:
            ingreso = Decimal(0)
        resultado.append({"fecha": m["fecha"], "ingreso": ingreso, "ganancia": ingreso - coste})
    return resultado


def calcular(conn: sqlite3.Connection, instrumento_id: int, grupo_id: int | None = None) -> dict:
    """Devuelve {"participaciones": ..., "invertido": ...} tras todas las operaciones.

    Con grupo_id solo cuentan las operaciones de ese grupo; sin él, las de todos los grupos
    juntas (la venta de un grupo se comprueba siempre contra las compras de su propio grupo).

    Lanza ValueError si en algún momento se vende más de lo que había.
    """
    pasos = historial(conn, instrumento_id, grupo_id)
    if not pasos:
        return {"participaciones": Decimal(0), "invertido": Decimal(0)}
    return {"participaciones": pasos[-1][1], "invertido": pasos[-1][2]}
