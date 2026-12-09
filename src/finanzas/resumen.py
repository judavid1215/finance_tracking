"""Resumen semanal y mensual de la cartera, en texto para Telegram.

La semana son los 7 días que terminan hoy (de hace 7 días, sin contarlo, a hoy). El mes es el
mes natural anterior a hoy (el 1 de diciembre resume noviembre entero). Todo en euros,
con los mismos criterios que la pestaña Análisis (ver analisis.py):

- ganancia = no realizada (cambio de valor − invertido) + realizada (ventas del periodo).
- rentabilidad = ganancia / (valor al empezar + aportado en el periodo).
- mejor activo: el instrumento con mayor rentabilidad en el periodo (solo cuentan los que tenían
  capital). Su ganancia en euros va al lado.

No consulta la red: usa los precios guardados (la web los refresca sola). Todo en Decimal.
"""

import sqlite3
from bisect import bisect_right
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from finanzas import divisas, evolucion, grupos

MESES_LARGOS = (
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
)  # fmt: skip
MESES = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")
DIAS = 7


def _estado(serie: list[dict], dia: date) -> dict | None:
    """La fila de la serie al cierre de `dia` (la última con fecha <= dia), o None."""
    i = bisect_right([f["fecha"] for f in serie], dia)
    return serie[i - 1] if i else None


def _ventana(serie: list[dict], inicio: date, fin: date) -> dict | None:
    """Cómo fue la serie entre `inicio` (sin contarlo) y `fin`. None si no había nada a `fin`."""
    final = _estado(serie, fin)
    if final is None:
        return None
    ini = _estado(serie, inicio)
    cero = Decimal(0)
    valor_ini = ini["valor"] if ini else cero
    ganancia_ini = ini["ganancia"] if ini else cero
    realizada_ini = ini["realizada"] if ini else cero
    aportado_ini = ini["aportado"] if ini else cero
    aportado = final["aportado"] - aportado_ini
    total = (final["ganancia"] - ganancia_ini) + (final["realizada"] - realizada_ini)
    capital = valor_ini + aportado
    return {
        "valor_inicio": valor_ini,
        "valor": final["valor"],
        "aportado": aportado,
        "ganancia": total,
        "rentabilidad": total / capital if capital else None,
    }


def _resumen(conn: sqlite3.Connection, tipo: str, inicio: date, fin: date) -> dict:
    """{"tipo", "desde", "hasta", "valor", "ganancia", "rentabilidad", "aportado", "grupos",
    "mejor"} o {"vacio": True} si no hay datos. "grupos" es [{"nombre", "valor"}] (el valor de
    cada grupo con inversiones, de mayor a menor); "mejor" es
    {"nombre", "ganancia", "rentabilidad"} o None.
    Lanza ValueError si falta un tipo de cambio. `inicio` no cuenta; `fin` sí."""
    total = _ventana(evolucion.serie(conn, destino=divisas.BASE), inicio, fin)
    if total is None:
        return {"vacio": True}
    por_grupo = []
    for g in grupos.listar(conn):
        v = _ventana(evolucion.serie(conn, g["id"], None, None, divisas.BASE), inicio, fin)
        if v is not None and v["valor"]:
            por_grupo.append({"nombre": g["nombre"], "valor": v["valor"]})
    por_grupo.sort(key=lambda g: -g["valor"])
    mejor = None
    ids = sorted({i for i, _ in evolucion._pares(conn, None, None)})
    for id_ in ids:
        v = _ventana(evolucion.serie(conn, None, id_, None, divisas.BASE), inicio, fin)
        if v is None or v["rentabilidad"] is None:
            continue
        if mejor is None or v["rentabilidad"] > mejor["rentabilidad"]:
            nombre = conn.execute(
                "SELECT nombre FROM instrumentos WHERE id = ?", (id_,)
            ).fetchone()[0]
            mejor = {
                "nombre": nombre,
                "ganancia": v["ganancia"],
                "rentabilidad": v["rentabilidad"],
            }
    return {
        "tipo": tipo,
        "desde": inicio + timedelta(days=1),
        "hasta": fin,
        "valor": total["valor"],
        "ganancia": total["ganancia"],
        "rentabilidad": total["rentabilidad"],
        "aportado": total["aportado"],
        "grupos": por_grupo,
        "mejor": mejor,
    }


def semanal(conn: sqlite3.Connection, hoy: date | None = None) -> dict:
    """Resumen de los 7 días que terminan hoy (ver _resumen)."""
    hoy = hoy or date.today()
    return _resumen(conn, "semanal", hoy - timedelta(days=DIAS), hoy)


def mensual(conn: sqlite3.Connection, hoy: date | None = None) -> dict:
    """Resumen del mes natural anterior a hoy (ver _resumen)."""
    hoy = hoy or date.today()
    fin = hoy.replace(day=1) - timedelta(days=1)
    return _resumen(conn, "mensual", fin.replace(day=1) - timedelta(days=1), fin)


def _euros(x: Decimal, signo: bool = False) -> str:
    """1234.5 -> '1.235 €' (con signo explícito si `signo`)."""
    n = f"{abs(x).quantize(Decimal(1), ROUND_HALF_UP):,}".replace(",", ".")
    marca = "-" if x < 0 else ("+" if signo else "")
    return f"{marca}{n} €"


def _porcentaje(x: Decimal | None) -> str:
    if x is None:
        return "—"
    return f"{x * 100:+.1f}".replace(".", ",") + " %"


def _fechas(desde: date, hasta: date) -> str:
    if desde.month == hasta.month:
        return f"{desde.day}–{hasta.day} {MESES[hasta.month - 1]}"
    return f"{desde.day} {MESES[desde.month - 1]}–{hasta.day} {MESES[hasta.month - 1]}"


def texto(datos: dict, tipo: str = "semanal") -> str:
    """El mensaje de Telegram a partir de semanal() o mensual()."""
    tipo = datos.get("tipo", tipo)
    mensual_ = tipo == "mensual"
    if datos.get("vacio"):
        return f"📊 Resumen {tipo}: todavía no hay datos de la cartera."
    if mensual_:
        h = datos["hasta"]
        cabecera = f"📅 Resumen mensual ({MESES_LARGOS[h.month - 1]} {h.year})"
    else:
        cabecera = f"📊 Resumen semanal ({_fechas(datos['desde'], datos['hasta'])})"
    lineas = [cabecera, f"Patrimonio: {_euros(datos['valor'])}"]
    lineas += [f"  · {g['nombre']}: {_euros(g['valor'])}" for g in datos["grupos"]]
    ganancia = _euros(datos["ganancia"], True)
    periodo = "del mes" if mensual_ else "de la semana"
    lineas.append(f"Ganancia {periodo}: {ganancia} ({_porcentaje(datos['rentabilidad'])})")
    if datos["aportado"]:
        lineas.append(f"Aportado: {_euros(datos['aportado'])}")
    m = datos["mejor"]
    if m:
        lineas.append(
            f"🏆 Mejor activo: {m['nombre']} {_porcentaje(m['rentabilidad'])} "
            f"({_euros(m['ganancia'], True)})"
        )
    return "\n".join(lineas)
