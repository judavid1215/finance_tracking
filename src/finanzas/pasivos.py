"""Pasivos (deudas) de un grupo: préstamos con cuota mensual automática y pignoraciones.

- Préstamo (hipoteca, préstamo personal): importe, fecha de inicio, interés anual y plazo. La cuota
  se calcula con el sistema francés y se genera un movimiento 'Cuota' (capital + intereses) por mes
  desde la fecha de inicio, el mismo día del mes (en meses cortos, el último día). Si el interés es
  variable se anotan cambios "desde una fecha"; las amortizaciones extraordinarias reducen el saldo
  y, a elección, el plazo (misma cuota) o la cuota (mismo plazo).
- Pignoración: importe fijo, sin cuotas ni intereses, hasta que se marca como terminada.

Las cuotas no se editan: `sincronizar` las vuelve a calcular desde cero con los datos del pasivo
(cambios de interés y extraordinarias), así que siempre son coherentes con ellos. Puede diferir
unos céntimos de lo que cobre el banco. Importes en Decimal, a céntimos.
"""

import calendar
import sqlite3
from bisect import bisect_right
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from finanzas.compras import _decimal

CENT = Decimal("0.01")
TIPOS = ("Prestamo", "Pignoracion")


def _redondear(x: Decimal) -> Decimal:
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


def sumar_meses(inicio: date, meses: int) -> date:
    """El mismo día `meses` más tarde; si el mes no tiene ese día, el último."""
    total = inicio.year * 12 + inicio.month - 1 + meses
    anio, mes = divmod(total, 12)
    mes += 1
    return date(anio, mes, min(inicio.day, calendar.monthrange(anio, mes)[1]))


def cuota_francesa(saldo: Decimal, interes_anual: Decimal, meses: int) -> Decimal:
    """Cuota mensual constante que amortiza `saldo` en `meses` al `interes_anual` (%)."""
    r = interes_anual / 100 / 12
    if r == 0:
        return _redondear(saldo / meses)
    return _redondear(saldo * r / (1 - (1 + r) ** -meses))


def _meses_con_cuota(saldo: Decimal, interes_anual: Decimal, cuota: Decimal) -> int:
    """Cuántas cuotas de `cuota` hacen falta para amortizar `saldo` (redondeado hacia arriba)."""
    r = interes_anual / 100 / 12
    if r == 0:
        n = saldo / cuota
    else:
        if saldo * r >= cuota:
            return 10**4
        n = -(1 - saldo * r / cuota).ln() / (1 + r).ln()
    return max(1, int(n.to_integral_value(rounding="ROUND_CEILING")))


def _porcentaje(valor) -> Decimal:
    """% de la deuda que es mío (0 < % <= 100). Vacío = 100."""
    if valor is None or str(valor).strip() == "":
        return Decimal(100)
    p = _decimal(valor, "% de la deuda")
    if p > 100:
        raise ValueError("% de la deuda: no puede pasar de 100")
    return p


def _leer(conn: sqlite3.Connection, pasivo_id: int) -> sqlite3.Row:
    fila = conn.execute("SELECT * FROM pasivos WHERE id = ?", (pasivo_id,)).fetchone()
    if fila is None:
        raise ValueError("No existe ese pasivo")
    return fila


def _calendario(conn: sqlite3.Connection, p: sqlite3.Row, hasta: date) -> dict:
    """Recorre el préstamo mes a mes hasta `hasta`. Devuelve:
    cuotas [(fecha, capital, intereses)], saldo (tras todo lo ocurrido hasta `hasta`),
    excedida (True si alguna extraordinaria era mayor que el saldo de ese momento)."""
    inicio = date.fromisoformat(p["fecha_inicio"])
    saldo = Decimal(p["importe"])
    meses = p["plazo_meses"]
    eventos = []  # (fecha, orden, datos): los cambios de interés van antes que las extraordinarias
    for r in conn.execute("SELECT desde, interes FROM pasivos_intereses WHERE pasivo_id = ?", (p["id"],)):
        eventos.append((date.fromisoformat(r["desde"]), 0, Decimal(r["interes"]), None))
    for r in conn.execute(
        "SELECT fecha, capital, modo FROM pasivos_movimientos "
        "WHERE pasivo_id = ? AND tipo = 'Extraordinaria'",
        (p["id"],),
    ):
        eventos.append((date.fromisoformat(r["fecha"]), 1, Decimal(r["capital"]), r["modo"]))
    eventos.sort(key=lambda e: (e[0], e[1]))
    interes = Decimal(0)
    cuota = None
    cuotas = []
    excedida = False
    i = 0

    def aplicar(ev):
        nonlocal saldo, interes, cuota, meses, excedida
        _, orden, valor, modo = ev
        if orden == 0:
            interes = valor
            if saldo > 0:
                cuota = cuota_francesa(saldo, interes, max(meses, 1))
            return
        if valor > saldo:
            excedida = True
            valor = saldo
        saldo -= valor
        if saldo == 0:
            return
        if modo == "cuota":
            cuota = cuota_francesa(saldo, interes, max(meses, 1))
        else:
            meses = _meses_con_cuota(saldo, interes, cuota)

    # El interés inicial (fecha_inicio) abre la lista: se aplica antes de calcular la primera cuota.
    k = 0
    while True:
        k += 1
        fecha_k = sumar_meses(inicio, k)
        # Antes de la cuota k: cambios de interés hasta su fecha y extraordinarias anteriores a ella.
        while i < len(eventos) and (
            eventos[i][0] < fecha_k or (eventos[i][1] == 0 and eventos[i][0] <= fecha_k)
        ):
            aplicar(eventos[i])
            i += 1
        if saldo == 0 or fecha_k > hasta:
            break
        inter = _redondear(saldo * interes / 100 / 12)
        if meses <= 1 or cuota - inter >= saldo:
            capital = saldo
        else:
            capital = cuota - inter
        saldo -= capital
        meses -= 1
        cuotas.append((fecha_k, capital, inter))
    # Extraordinarias que quedan entre la última cuota y `hasta`
    while i < len(eventos) and eventos[i][0] <= hasta:
        aplicar(eventos[i])
        i += 1
    return {"cuotas": cuotas, "saldo": saldo, "excedida": excedida}


def _fin(inicio: date, plazo: int) -> date:
    return sumar_meses(inicio, plazo + 1)


def sincronizar(conn: sqlite3.Connection, pasivo_id: int, hoy: date) -> None:
    """Regenera las cuotas de un préstamo con fecha hasta `hoy` (o hasta que se dé por terminado)."""
    p = _leer(conn, pasivo_id)
    if p["tipo"] != "Prestamo":
        return
    hasta = hoy
    if p["fecha_cierre"]:
        hasta = min(hoy, date.fromisoformat(p["fecha_cierre"]))
    cal = _calendario(conn, p, hasta)
    conn.execute("DELETE FROM pasivos_movimientos WHERE pasivo_id = ? AND tipo = 'Cuota'", (pasivo_id,))
    conn.executemany(
        "INSERT INTO pasivos_movimientos (pasivo_id, fecha, tipo, capital, intereses) "
        "VALUES (?, ?, 'Cuota', ?, ?)",
        [(pasivo_id, f.isoformat(), str(c), str(i)) for f, c, i in cal["cuotas"]],
    )
    conn.commit()


def sincronizar_todos(conn: sqlite3.Connection, hoy: date) -> None:
    for (id_,) in conn.execute("SELECT id FROM pasivos WHERE tipo = 'Prestamo'").fetchall():
        sincronizar(conn, id_, hoy)


def _comun(conn, nombre, grupo_id, importe, fecha_inicio):
    nombre = (nombre or "").strip()
    if not nombre:
        raise ValueError("El pasivo necesita un nombre")
    if conn.execute("SELECT 1 FROM grupos WHERE id = ?", (grupo_id,)).fetchone() is None:
        raise ValueError("No existe el grupo")
    if not isinstance(fecha_inicio, date):
        raise ValueError("fecha de inicio no válida")
    return nombre, _decimal(importe, "importe")


def anadir_prestamo(
    conn: sqlite3.Connection,
    nombre: str,
    grupo_id: int,
    importe,
    fecha_inicio: date,
    interes,
    anios,
    variable: bool = False,
    hoy: date | None = None,
    porcentaje=None,
) -> int:
    """Crea un préstamo y genera sus cuotas hasta `hoy`. `anios` puede ser decimal (2,5 = 30 meses).
    `porcentaje`: parte de la deuda que es mía (por defecto 100)."""
    nombre, importe = _comun(conn, nombre, grupo_id, importe, fecha_inicio)
    interes = _decimal(interes, "interés", permitir_cero=True)
    porcentaje = _porcentaje(porcentaje)
    meses = int((_decimal(anios, "años") * 12).to_integral_value(rounding=ROUND_HALF_UP))
    if meses < 1:
        raise ValueError("años: el plazo mínimo es 1 mes")
    try:
        cur = conn.execute(
            "INSERT INTO pasivos (nombre, grupo_id, tipo, importe, fecha_inicio, plazo_meses, variable, "
            "porcentaje) VALUES (?, ?, 'Prestamo', ?, ?, ?, ?, ?)",
            (nombre, grupo_id, str(importe), fecha_inicio.isoformat(), meses, int(bool(variable)),
             str(porcentaje)),
        )
    except sqlite3.IntegrityError:
        conn.rollback()
        raise ValueError(f"Ya existe el pasivo '{nombre}'") from None
    conn.execute(
        "INSERT INTO pasivos_intereses (pasivo_id, desde, interes) VALUES (?, ?, ?)",
        (cur.lastrowid, fecha_inicio.isoformat(), str(interes)),
    )
    conn.commit()
    sincronizar(conn, cur.lastrowid, hoy or date.today())
    return cur.lastrowid


def anadir_pignoracion(
    conn: sqlite3.Connection, nombre: str, grupo_id: int, importe, fecha_inicio: date
) -> int:
    nombre, importe = _comun(conn, nombre, grupo_id, importe, fecha_inicio)
    try:
        cur = conn.execute(
            "INSERT INTO pasivos (nombre, grupo_id, tipo, importe, fecha_inicio) "
            "VALUES (?, ?, 'Pignoracion', ?, ?)",
            (nombre, grupo_id, str(importe), fecha_inicio.isoformat()),
        )
    except sqlite3.IntegrityError:
        conn.rollback()
        raise ValueError(f"Ya existe el pasivo '{nombre}'") from None
    conn.commit()
    return cur.lastrowid


def editar(
    conn: sqlite3.Connection,
    pasivo_id: int,
    nombre: str,
    grupo_id: int,
    importe,
    fecha_inicio: date,
    hoy: date,
    interes=None,
    anios=None,
    variable: bool = False,
    porcentaje=None,
) -> None:
    """Cambia los datos de un pasivo y recalcula todo (cuotas incluidas). Las amortizaciones
    extraordinarias y los cambios de interés se conservan: si los nuevos datos los dejan sin
    sentido (anteriores al nuevo inicio, mayores que el saldo...) es ValueError y no cambia nada.
    El tipo (Préstamo / Pignoración) no se cambia. Para un préstamo, `interes` es el inicial."""
    p = _leer(conn, pasivo_id)
    nombre, importe = _comun(conn, nombre, grupo_id, importe, fecha_inicio)
    prestamo = p["tipo"] == "Prestamo"
    inicio_viejo = p["fecha_inicio"]
    try:
        meses = None
        pct = _porcentaje(porcentaje) if prestamo else Decimal(100)
        if prestamo:
            interes = _decimal(interes, "interés", permitir_cero=True)
            meses = int((_decimal(anios, "años") * 12).to_integral_value(rounding=ROUND_HALF_UP))
            if meses < 1:
                raise ValueError("años: el plazo mínimo es 1 mes")
        if p["fecha_cierre"] and fecha_inicio > date.fromisoformat(p["fecha_cierre"]):
            raise ValueError("La fecha de inicio es posterior a la de cierre")
        conn.execute(
            "UPDATE pasivos SET nombre = ?, grupo_id = ?, importe = ?, fecha_inicio = ?, "
            "plazo_meses = ?, variable = ?, porcentaje = ? WHERE id = ?",
            (nombre, grupo_id, str(importe), fecha_inicio.isoformat(), meses, int(bool(variable)),
             str(pct), pasivo_id),
        )
        if prestamo:
            cambios = [
                r["desde"] for r in conn.execute(
                    "SELECT desde FROM pasivos_intereses WHERE pasivo_id = ? AND desde != ?",
                    (pasivo_id, inicio_viejo),
                )
            ]
            if any(d <= fecha_inicio.isoformat() for d in cambios):
                raise ValueError(
                    "Hay cambios de interés anteriores a la nueva fecha de inicio: quítalos antes"
                )
            if cambios and not variable:
                raise ValueError("Quita antes los cambios de interés para pasar a interés fijo")
            conn.execute(
                "UPDATE pasivos_intereses SET desde = ?, interes = ? WHERE pasivo_id = ? AND desde = ?",
                (fecha_inicio.isoformat(), str(interes), pasivo_id, inicio_viejo),
            )
            extras = [
                date.fromisoformat(r["fecha"]) for r in conn.execute(
                    "SELECT fecha FROM pasivos_movimientos WHERE pasivo_id = ? AND tipo = 'Extraordinaria'",
                    (pasivo_id,),
                )
            ]
            if any(f < fecha_inicio for f in extras):
                raise ValueError(
                    "Hay amortizaciones extraordinarias anteriores a la nueva fecha de inicio: edítalas antes"
                )
            if _calendario(conn, _leer(conn, pasivo_id), max([hoy, *extras]))["excedida"]:
                raise ValueError("Con estos datos las amortizaciones extraordinarias superan el saldo")
    except sqlite3.IntegrityError:
        conn.rollback()
        raise ValueError(f"Ya existe el pasivo '{nombre}'") from None
    except ValueError:
        conn.rollback()
        raise
    conn.commit()
    sincronizar(conn, pasivo_id, hoy)


def borrar(conn: sqlite3.Connection, pasivo_id: int) -> bool:
    cur = conn.execute("DELETE FROM pasivos WHERE id = ?", (pasivo_id,))
    conn.commit()
    return cur.rowcount == 1


def cambiar_interes(conn: sqlite3.Connection, pasivo_id: int, desde: date, interes, hoy: date) -> None:
    """Interés anual (%) de un préstamo variable a partir de `desde` (sustituye uno de esa fecha)."""
    p = _leer(conn, pasivo_id)
    if p["tipo"] != "Prestamo" or not p["variable"]:
        raise ValueError("Solo los préstamos de interés variable admiten cambios de interés")
    if desde <= date.fromisoformat(p["fecha_inicio"]):
        raise ValueError("El cambio debe ser posterior a la fecha de inicio")
    conn.execute(
        "INSERT OR REPLACE INTO pasivos_intereses (pasivo_id, desde, interes) VALUES (?, ?, ?)",
        (pasivo_id, desde.isoformat(), str(_decimal(interes, "interés", permitir_cero=True))),
    )
    conn.commit()
    sincronizar(conn, pasivo_id, hoy)


def borrar_cambio_interes(conn: sqlite3.Connection, pasivo_id: int, desde: date, hoy: date) -> bool:
    """Quita un cambio de interés (el inicial no se puede quitar)."""
    p = _leer(conn, pasivo_id)
    if desde.isoformat() == p["fecha_inicio"]:
        raise ValueError("No se puede quitar el interés inicial")
    cur = conn.execute(
        "DELETE FROM pasivos_intereses WHERE pasivo_id = ? AND desde = ?", (pasivo_id, desde.isoformat())
    )
    conn.commit()
    sincronizar(conn, pasivo_id, hoy)
    return cur.rowcount == 1


def amortizar(
    conn: sqlite3.Connection, pasivo_id: int, fecha: date, importe, modo: str, hoy: date
) -> int:
    """Amortización extraordinaria de un préstamo. `modo`: 'plazo' o 'cuota'.
    ValueError (y no guarda nada) si es anterior al inicio o mayor que el saldo de ese momento."""
    p = _leer(conn, pasivo_id)
    if p["tipo"] != "Prestamo":
        raise ValueError("Solo los préstamos admiten amortizaciones extraordinarias")
    if modo not in ("plazo", "cuota"):
        raise ValueError("modo debe ser 'plazo' o 'cuota'")
    if fecha < date.fromisoformat(p["fecha_inicio"]):
        raise ValueError("La amortización es anterior al inicio del préstamo")
    importe = _decimal(importe, "importe")
    cur = conn.execute(
        "INSERT INTO pasivos_movimientos (pasivo_id, fecha, tipo, capital, intereses, modo) "
        "VALUES (?, ?, 'Extraordinaria', ?, '0', ?)",
        (pasivo_id, fecha.isoformat(), str(importe), modo),
    )
    if _calendario(conn, _leer(conn, pasivo_id), max(hoy, fecha))["excedida"]:
        conn.rollback()
        raise ValueError("La amortización es mayor que el saldo pendiente en esa fecha")
    conn.commit()
    sincronizar(conn, pasivo_id, hoy)
    return cur.lastrowid


def editar_amortizacion(
    conn: sqlite3.Connection, pasivo_id: int, mov_id: int, fecha: date, importe, modo: str, hoy: date
) -> None:
    """Cambia fecha, importe y modo de una amortización extraordinaria y recalcula las cuotas.
    Mismas validaciones que `amortizar`; si falla no cambia nada."""
    p = _leer(conn, pasivo_id)
    if modo not in ("plazo", "cuota"):
        raise ValueError("modo debe ser 'plazo' o 'cuota'")
    if fecha < date.fromisoformat(p["fecha_inicio"]):
        raise ValueError("La amortización es anterior al inicio del préstamo")
    importe = _decimal(importe, "importe")
    cur = conn.execute(
        "UPDATE pasivos_movimientos SET fecha = ?, capital = ?, modo = ? "
        "WHERE id = ? AND pasivo_id = ? AND tipo = 'Extraordinaria'",
        (fecha.isoformat(), str(importe), modo, mov_id, pasivo_id),
    )
    if cur.rowcount != 1:
        conn.rollback()
        raise ValueError("No existe esa amortización")
    if _calendario(conn, _leer(conn, pasivo_id), max(hoy, fecha))["excedida"]:
        conn.rollback()
        raise ValueError("La amortización es mayor que el saldo pendiente en esa fecha")
    conn.commit()
    sincronizar(conn, pasivo_id, hoy)


def borrar_amortizacion(conn: sqlite3.Connection, pasivo_id: int, mov_id: int, hoy: date) -> bool:
    cur = conn.execute(
        "DELETE FROM pasivos_movimientos WHERE id = ? AND pasivo_id = ? AND tipo = 'Extraordinaria'",
        (mov_id, pasivo_id),
    )
    conn.commit()
    sincronizar(conn, pasivo_id, hoy)
    return cur.rowcount == 1


def cerrar(conn: sqlite3.Connection, pasivo_id: int, fecha: date, hoy: date) -> None:
    """Da el pasivo por terminado (saldo 0 desde `fecha`). En un préstamo se dejan de generar cuotas."""
    p = _leer(conn, pasivo_id)
    if fecha < date.fromisoformat(p["fecha_inicio"]):
        raise ValueError("La fecha es anterior al inicio")
    conn.execute("UPDATE pasivos SET fecha_cierre = ? WHERE id = ?", (fecha.isoformat(), pasivo_id))
    conn.commit()
    sincronizar(conn, pasivo_id, hoy)


def reabrir(conn: sqlite3.Connection, pasivo_id: int, hoy: date) -> None:
    _leer(conn, pasivo_id)
    conn.execute("UPDATE pasivos SET fecha_cierre = NULL WHERE id = ?", (pasivo_id,))
    conn.commit()
    sincronizar(conn, pasivo_id, hoy)


def saldo(conn: sqlite3.Connection, pasivo_id: int, fecha: date) -> Decimal:
    """Lo que se debe en `fecha` (a final del día). 0 si aún no empezó o ya se dio por terminado."""
    p = _leer(conn, pasivo_id)
    if fecha < date.fromisoformat(p["fecha_inicio"]):
        return Decimal(0)
    if p["fecha_cierre"] and fecha >= date.fromisoformat(p["fecha_cierre"]):
        return Decimal(0)
    importe = Decimal(p["importe"])
    if p["tipo"] == "Pignoracion":
        return importe
    pagado = sum(
        (Decimal(r["capital"]) for r in conn.execute(
            "SELECT capital FROM pasivos_movimientos WHERE pasivo_id = ? AND fecha <= ?",
            (pasivo_id, fecha.isoformat()),
        )),
        Decimal(0),
    )
    return max(importe - pagado, Decimal(0))


def saldos(conn: sqlite3.Connection, grupo_id: int | None = None):
    """Función dia -> deuda total pendiente a final de ese día (en euros), de todos los pasivos o
    solo de los de un grupo. Mismas reglas que `saldo`, pero lee los datos una sola vez, para
    poder evaluarla en cada día de una serie. Las cuotas que haya guardadas son las que cuentan
    (`listar` / `sincronizar_todos` las mantienen al día)."""
    sql = "SELECT id, tipo, importe, fecha_inicio, fecha_cierre, porcentaje FROM pasivos"
    params = ()
    if grupo_id is not None:
        sql += " WHERE grupo_id = ?"
        params = (grupo_id,)
    pasivos_ = []
    for p in conn.execute(sql, params).fetchall():
        pagos = [
            (r["fecha"], Decimal(r["capital"]))
            for r in conn.execute(
                "SELECT fecha, capital FROM pasivos_movimientos WHERE pasivo_id = ? ORDER BY fecha",
                (p["id"],),
            )
        ]
        fechas, acumulado, total = [], [], Decimal(0)
        for f, c in pagos:
            total += c
            fechas.append(f)
            acumulado.append(total)
        pasivos_.append((
            p["tipo"], Decimal(p["importe"]), p["fecha_inicio"], p["fecha_cierre"], fechas, acumulado,
            Decimal(p["porcentaje"]) / 100,
        ))

    def deuda(dia: date) -> Decimal:
        """Mi parte de la deuda (cada pasivo según su % de deuda)."""
        iso = dia.isoformat()
        suma = Decimal(0)
        for tipo, importe, inicio, cierre, fechas, acumulado, parte in pasivos_:
            if iso < inicio or (cierre and iso >= cierre):
                continue
            if tipo == "Pignoracion":
                suma += importe * parte
                continue
            i = bisect_right(fechas, iso)
            suma += max(importe - (acumulado[i - 1] if i else Decimal(0)), Decimal(0)) * parte
        return suma

    return deuda


def listar(conn: sqlite3.Connection, hoy: date) -> list[dict]:
    """Todos los pasivos con su estado a `hoy` (las cuotas pendientes de generar ya se generan)."""
    sincronizar_todos(conn, hoy)
    salida = []
    for p in conn.execute(
        "SELECT p.*, g.nombre AS grupo FROM pasivos p JOIN grupos g ON g.id = p.grupo_id "
        "ORDER BY g.nombre COLLATE NOCASE, p.nombre COLLATE NOCASE"
    ).fetchall():
        importe = Decimal(p["importe"])
        pasivo = {
            "id": p["id"],
            "nombre": p["nombre"],
            "grupo_id": p["grupo_id"],
            "grupo": p["grupo"],
            "tipo": p["tipo"],
            "importe": importe,
            "fecha_inicio": date.fromisoformat(p["fecha_inicio"]),
            "fecha_cierre": date.fromisoformat(p["fecha_cierre"]) if p["fecha_cierre"] else None,
            "saldo": saldo(conn, p["id"], hoy),
            "porcentaje": Decimal(p["porcentaje"]),
            "movimientos": [],
        }
        if p["tipo"] == "Prestamo":
            movs = conn.execute(
                "SELECT id, fecha, tipo, capital, intereses, modo FROM pasivos_movimientos "
                "WHERE pasivo_id = ? ORDER BY fecha DESC, id DESC",
                (p["id"],),
            ).fetchall()
            intereses = list(conn.execute(
                "SELECT desde, interes FROM pasivos_intereses WHERE pasivo_id = ? ORDER BY desde",
                (p["id"],),
            ))
            cerrado = p["fecha_cierre"] is not None and p["fecha_cierre"] <= hoy.isoformat()
            futuro = _calendario(conn, p, _fin(date.fromisoformat(p["fecha_inicio"]), p["plazo_meses"]))
            pendientes = [c for c in futuro["cuotas"] if c[0] > hoy]
            pasivo.update(
                variable=bool(p["variable"]),
                plazo_meses=p["plazo_meses"],
                interes=(
                    Decimal([i for i in intereses if i["desde"] <= hoy.isoformat()][-1]["interes"])
                    if not cerrado else None
                ),
                intereses_historial=[
                    {"desde": date.fromisoformat(i["desde"]), "interes": Decimal(i["interes"])}
                    for i in intereses
                ],
                cuota=(pendientes[0][1] + pendientes[0][2]) if pendientes and not cerrado else None,
                fin_estimado=(pendientes[-1][0] if pendientes else None) if not cerrado else None,
                cuotas_pagadas=sum(1 for m in movs if m["tipo"] == "Cuota"),
                capital_pagado=sum((Decimal(m["capital"]) for m in movs), Decimal(0)),
                intereses_pagados=sum((Decimal(m["intereses"]) for m in movs), Decimal(0)),
                # Para el gráfico: lo pagado (cuotas y extraordinarias) y lo previsto (cuotas futuras)
                calendario=[
                    {"fecha": date.fromisoformat(m["fecha"]), "capital": Decimal(m["capital"]),
                     "intereses": Decimal(m["intereses"]), "pagado": True}
                    for m in reversed(movs)
                ] + (
                    [] if cerrado else
                    [{"fecha": f, "capital": c, "intereses": i, "pagado": False} for f, c, i in pendientes]
                ),
                movimientos=[
                    {
                        "id": m["id"],
                        "fecha": date.fromisoformat(m["fecha"]),
                        "tipo": m["tipo"],
                        "capital": Decimal(m["capital"]),
                        "intereses": Decimal(m["intereses"]),
                        "modo": m["modo"],
                    }
                    for m in movs
                ],
            )
        salida.append(pasivo)
    return salida


def cuadro(conn: sqlite3.Connection, pasivo_id: int, hoy: date) -> dict:
    """Cuadro de amortización completo de un préstamo: lo pagado hasta `hoy` y lo previsto después.

    Cada fila: fecha, tipo ('Cuota' o 'Extraordinaria'), nº de cuota, cuota total, capital,
    intereses, saldo pendiente tras la fila y si ya está pagada. Las cifras son las del banco
    (100 %); `porcentaje` indica qué parte es mía. Si el préstamo está terminado, no hay previsión.
    """
    p = _leer(conn, pasivo_id)
    if p["tipo"] != "Prestamo":
        raise ValueError("Solo los préstamos tienen cuadro de amortización")
    sincronizar(conn, pasivo_id, hoy)
    movs = conn.execute(
        "SELECT fecha, tipo, capital, intereses FROM pasivos_movimientos WHERE pasivo_id = ? "
        "ORDER BY fecha, CASE tipo WHEN 'Cuota' THEN 0 ELSE 1 END, id",
        (pasivo_id,),
    ).fetchall()
    filas = [
        (date.fromisoformat(m["fecha"]), m["tipo"], Decimal(m["capital"]), Decimal(m["intereses"]), True)
        for m in movs
    ]
    cerrado = p["fecha_cierre"] is not None and p["fecha_cierre"] <= hoy.isoformat()
    if not cerrado:
        futuro = _calendario(conn, p, _fin(date.fromisoformat(p["fecha_inicio"]), p["plazo_meses"]))
        filas += [(f, "Cuota", c, i, False) for f, c, i in futuro["cuotas"] if f > hoy]
    saldo_ = Decimal(p["importe"])
    n = 0
    salida = []
    for fecha, tipo, capital, intereses, pagada in filas:
        saldo_ -= capital
        if tipo == "Cuota":
            n += 1
        salida.append({
            "fecha": fecha,
            "tipo": tipo,
            "numero": n if tipo == "Cuota" else None,
            "cuota": capital + intereses if tipo == "Cuota" else capital,
            "capital": capital,
            "intereses": intereses,
            "saldo": max(saldo_, Decimal(0)),
            "pagada": pagada,
        })
    return {
        "nombre": p["nombre"],
        "importe": Decimal(p["importe"]),
        "porcentaje": Decimal(p["porcentaje"]),
        "filas": salida,
        "total_capital": sum((f["capital"] for f in salida), Decimal(0)),
        "total_intereses": sum((f["intereses"] for f in salida), Decimal(0)),
    }


def ingresos_mensuales(conn: sqlite3.Connection) -> Decimal | None:
    """Ingresos netos al mes (euros) que el usuario ha indicado, o None si no los ha puesto."""
    f = conn.execute("SELECT valor FROM ajustes WHERE clave = 'ingresos_mensuales'").fetchone()
    return Decimal(f["valor"]) if f else None


def fijar_ingresos(conn: sqlite3.Connection, valor) -> None:
    """Guarda los ingresos mensuales; vacío o 0 los borra."""
    texto = str(valor if valor is not None else "").strip().replace(",", ".")
    if texto in ("", "0"):
        conn.execute("DELETE FROM ajustes WHERE clave = 'ingresos_mensuales'")
    else:
        try:
            v = Decimal(texto)
        except Exception:
            raise ValueError("los ingresos deben ser un número")
        if not v.is_finite() or v < 0:
            raise ValueError("los ingresos deben ser un número positivo")
        conn.execute(
            "INSERT INTO ajustes (clave, valor) VALUES ('ingresos_mensuales', ?) "
            "ON CONFLICT(clave) DO UPDATE SET valor = excluded.valor",
            (str(v),),
        )
    conn.commit()
