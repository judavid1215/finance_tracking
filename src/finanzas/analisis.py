"""Análisis de la cartera por periodos (meses o años): cuánto se ganó o perdió en cada uno.

Se puede analizar todo, un grupo, un tipo de instrumento (Fondo, ETF…) o un instrumento, y
combinar esos filtros (ver evolucion.serie). Todos usan el mismo cálculo; solo cambia qué
posiciones cuentan y, por tanto, la divisa (la de moneda(): la del instrumento si todos
comparten divisa y el euro si hay mezcla).

Por periodo:

- aportado: compras del periodo (con su comisión).
- vendido: ingresos de las ventas del periodo (menos comisión).
- no realizada: cambio en (valor − invertido) entre el inicio y el final. Las compras no cuentan
  como ganancia, pero su comisión sí es un coste.
- realizada: ganancia de las ventas del periodo con el coste medio del momento (y la comisión de
  red de los envíos, como pérdida). No se puede sacar de la serie: al vender, la serie olvida
  la ganancia vendida.
- total = realizada + no realizada.
- rentabilidad = total / capital de partida, donde el capital es el valor al empezar el periodo
  más lo aportado en él (None si es 0). Es una aproximación sencilla; el TWR queda para más
  adelante.

El periodo en curso se calcula hasta hoy y va marcado como parcial. Los periodos anteriores a la
primera operación no aparecen. Con una divisa distinta a la de la serie, lo realizado se
convierte al cambio del día de la venta y el valor al cambio de cada día, así que la ganancia en
euros incluye el efecto del tipo de cambio. Todo en Decimal.
"""

import calendar
import sqlite3
from bisect import bisect_right
from datetime import date
from decimal import Decimal

from finanzas import divisas, evolucion, grupos, instrumentos

GRANULARIDADES = ("mes", "anio")


def _limites(dia: date, granularidad: str) -> tuple[date, date]:
    """Primer y último día del mes o año que contiene `dia`."""
    if granularidad == "anio":
        return date(dia.year, 1, 1), date(dia.year, 12, 31)
    return (
        date(dia.year, dia.month, 1),
        date(dia.year, dia.month, calendar.monthrange(dia.year, dia.month)[1]),
    )


def _siguiente(inicio: date, granularidad: str) -> date:
    if granularidad == "anio":
        return date(inicio.year + 1, 1, 1)
    return date(inicio.year + inicio.month // 12, inicio.month % 12 + 1, 1)


def _etiqueta(inicio: date, granularidad: str) -> str:
    return f"{inicio.year}" if granularidad == "anio" else f"{inicio.year}-{inicio.month:02d}"


def periodos(
    conn: sqlite3.Connection,
    granularidad: str = "mes",
    grupo_id: int | None = None,
    instrumento_id: int | None = None,
    tipo: str | None = None,
    hoy: date | None = None,
    destino: str | None = None,
) -> dict:
    """{"moneda": divisa, "filas": [...]} con una fila por mes o año, del más antiguo al más
    reciente: {"periodo" ("2026-03" o "2026"), "inicio", "fin" (hasta hoy si es el actual),
    "parcial", "valor_inicio", "valor_fin", "aportado", "vendido", "realizada", "no_realizada",
    "total", "rentabilidad"}. Sin operaciones o sin precios, "filas" está vacía.

    Con `destino` todo va en esa divisa en vez de la de moneda().
    Lanza ValueError con una granularidad desconocida, o si falta un tipo de cambio.
    """
    if granularidad not in GRANULARIDADES:
        raise ValueError(f"granularidad desconocida: {granularidad!r}")
    hoy = hoy or date.today()
    destino = destino or evolucion.moneda(conn, grupo_id, instrumento_id, tipo)
    serie = evolucion.serie(conn, grupo_id, instrumento_id, tipo, destino)
    if not serie:
        return {"moneda": destino, "filas": []}
    dias = [f["fecha"] for f in serie]
    compras = [
        (a["fecha"], a["importe"])
        for a in evolucion.aportaciones(conn, grupo_id, instrumento_id, tipo, destino)
    ]
    eventos = evolucion.realizadas(conn, grupo_id, instrumento_id, tipo, destino)

    def estado(dia):
        """(valor, ganancia no realizada) al cierre de `dia`; ceros si aún no había nada."""
        i = bisect_right(dias, dia)
        return (serie[i - 1]["valor"], serie[i - 1]["ganancia"]) if i else (Decimal(0), Decimal(0))

    filas = []
    inicio, _ = _limites(dias[0], granularidad)
    while inicio <= hoy:
        _, fin_natural = _limites(inicio, granularidad)
        fin = min(fin_natural, hoy)
        valor_ini, ganancia_ini = estado(inicio.fromordinal(inicio.toordinal() - 1))
        valor_fin, ganancia_fin = estado(fin)
        aportado = sum((x for d, x in compras if inicio <= d <= fin), Decimal(0))
        vendido = sum((i for d, i, _ in eventos if inicio <= d <= fin), Decimal(0))
        realizada = sum((g for d, _, g in eventos if inicio <= d <= fin), Decimal(0))
        no_realizada = ganancia_fin - ganancia_ini
        total = realizada + no_realizada
        capital = valor_ini + aportado
        filas.append(
            {
                "periodo": _etiqueta(inicio, granularidad),
                "inicio": inicio,
                "fin": fin,
                "parcial": fin < fin_natural,
                "valor_inicio": valor_ini,
                "valor_fin": valor_fin,
                "aportado": aportado,
                "vendido": vendido,
                "realizada": realizada,
                "no_realizada": no_realizada,
                "total": total,
                "rentabilidad": total / capital if capital else None,
            }
        )
        inicio = _siguiente(inicio, granularidad)
    return {"moneda": destino, "filas": filas}


def flujo(
    conn: sqlite3.Connection,
    granularidad: str = "mes",
    grupo_id: int | None = None,
    instrumento_id: int | None = None,
    tipo: str | None = None,
    hoy: date | None = None,
) -> list[dict]:
    """Flujo de cartera por mes o año, siempre en euros (al cambio del día de cada operación):
    {"periodo", "parcial", "aportado", "vendido", "neto"} con neto = aportado − vendido (positivo:
    entra dinero a la cartera; negativo: sale). No necesita precios, solo operaciones. Vacía si no
    hay ninguna."""
    if granularidad not in GRANULARIDADES:
        raise ValueError(f"granularidad desconocida: {granularidad!r}")
    hoy = hoy or date.today()
    compras = [
        (a["fecha"], a["importe"])
        for a in evolucion.aportaciones(
            conn, grupo_id, instrumento_id, tipo, destino=divisas.BASE
        )
    ]
    ventas = [
        (d, i)
        for d, i, _ in evolucion.realizadas(conn, grupo_id, instrumento_id, tipo, divisas.BASE)
    ]
    fechas = [d for d, _ in compras + ventas]
    if not fechas:
        return []
    filas = []
    inicio, _ = _limites(min(fechas), granularidad)
    while inicio <= hoy:
        _, fin_natural = _limites(inicio, granularidad)
        fin = min(fin_natural, hoy)
        aportado = sum((x for d, x in compras if inicio <= d <= fin), Decimal(0))
        vendido = sum((x for d, x in ventas if inicio <= d <= fin), Decimal(0))
        filas.append(
            {
                "periodo": _etiqueta(inicio, granularidad),
                "parcial": fin < fin_natural,
                "aportado": aportado,
                "vendido": vendido,
                "neto": aportado - vendido,
            }
        )
        inicio = _siguiente(inicio, granularidad)
    return filas


def desglose(
    conn: sqlite3.Connection,
    periodo: str,
    grupo_id: int | None = None,
    instrumento_id: int | None = None,
    tipo: str | None = None,
    hoy: date | None = None,
) -> dict:
    """Cómo se reparte un periodo ("2026-03" o "2026") entre los instrumentos de lo elegido:
    {"periodo", "moneda", "filas": [...]}, una fila por instrumento con movimiento en el periodo:
    {"id", "nombre", "tipo", "aportado", "vendido", "neto" (flujo, en euros), "total", "realizada",
    "no_realizada", "capital" (valor al empezar + aportado), "rentabilidad" (de ese instrumento), "aporte" (su parte de la rentabilidad
    del conjunto: total / capital del conjunto, así los aportes suman la rentabilidad total)}.
    Los importes de rentabilidad van en la divisa del conjunto ("moneda"), para que sumen.

    Lanza ValueError con un periodo mal escrito, o si falta un tipo de cambio.
    """
    if len(periodo) == 4 and periodo.isdigit():
        granularidad = "anio"
    elif len(periodo) == 7 and periodo[:4].isdigit() and periodo[4] == "-" and periodo[5:].isdigit():
        granularidad = "mes"
    else:
        raise ValueError(f"periodo desconocido: {periodo!r}")
    destino = evolucion.moneda(conn, grupo_id, instrumento_id, tipo)
    ids = sorted({i for i, _ in evolucion._pares(conn, grupo_id, instrumento_id, tipo)})
    partes = []
    for id_ in ids:
        nombre, tipo_i = conn.execute(
            "SELECT nombre, tipo FROM instrumentos WHERE id = ?", (id_,)
        ).fetchone()
        r = periodos(conn, granularidad, grupo_id, id_, tipo, hoy, destino)
        rent = next((f for f in r["filas"] if f["periodo"] == periodo), None)
        flu = next(
            (f for f in flujo(conn, granularidad, grupo_id, id_, tipo, hoy) if f["periodo"] == periodo),
            None,
        )
        if rent is None and flu is None:
            continue
        partes.append((id_, nombre, tipo_i, rent, flu))
    capital = sum(
        (r["valor_inicio"] + r["aportado"] for _, _, _, r, _ in partes if r), Decimal(0)
    )
    filas = []
    for id_, nombre, tipo_i, rent, flu in partes:
        cero = Decimal(0)
        filas.append(
            {
                "id": id_,
                "nombre": nombre,
                "tipo": tipo_i,
                "aportado": flu["aportado"] if flu else cero,
                "vendido": flu["vendido"] if flu else cero,
                "neto": flu["neto"] if flu else cero,
                "total": rent["total"] if rent else cero,
                "realizada": rent["realizada"] if rent else cero,
                "no_realizada": rent["no_realizada"] if rent else cero,
                "capital": rent["valor_inicio"] + rent["aportado"] if rent else cero,
                "rentabilidad": rent["rentabilidad"] if rent else None,
                "aporte": rent["total"] / capital if rent and capital else None,
            }
        )
    return {"periodo": periodo, "moneda": destino, "filas": filas}


def hijos(
    conn: sqlite3.Connection,
    granularidad: str = "mes",
    grupo_id: int | None = None,
    tipo: str | None = None,
    hoy: date | None = None,
) -> dict:
    """Los elementos del nivel siguiente, cada uno con su análisis (ver periodos()):
    {"nivel": "grupo" | "tipo" | "instrumento", "hijos": [{"id", "nombre", "moneda", "filas"}]}.

    - Sin filtros: un hijo por grupo con operaciones.
    - Con grupo: un hijo por tipo de instrumento de ese grupo.
    - Con grupo y tipo: un hijo por instrumento de ese tipo en ese grupo. El id del hijo es el
      del instrumento, y el del tipo es su nombre.

    Solo salen los hijos con operaciones. Un tipo sin grupo no es un nivel de la navegación, pero
    se acepta: devuelve los instrumentos de ese tipo en todos los grupos.
    """
    pares = evolucion._pares(conn, grupo_id, None, tipo)
    hijos_ = []
    if grupo_id is None and tipo is None:
        nivel = "grupo"
        presentes = {g for _, g in pares}
        candidatos = [(g["id"], g["nombre"], {"grupo_id": g["id"]}) for g in grupos.listar(conn)]
        candidatos = [c for c in candidatos if c[0] in presentes]
    elif tipo is None:
        nivel = "tipo"
        presentes = {evolucion._tipo(conn, i) for i, _ in pares}
        candidatos = [
            (t, t, {"grupo_id": grupo_id, "tipo": t})
            for t in instrumentos.TIPOS
            if t in presentes
        ]
    else:
        nivel = "instrumento"
        ids = {i for i, _ in pares}
        candidatos = [
            (i["id"], i["nombre"], {"grupo_id": grupo_id, "instrumento_id": i["id"]})
            for i in instrumentos.listar(conn, tipo)
            if i["id"] in ids
        ]
    for id_, nombre, filtros in candidatos:
        r = periodos(conn, granularidad, hoy=hoy, **filtros)
        hijos_.append({"id": id_, "nombre": nombre, "moneda": r["moneda"], "filas": r["filas"]})
    return {"nivel": nivel, "hijos": hijos_}

