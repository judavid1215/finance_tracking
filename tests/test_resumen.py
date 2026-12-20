from datetime import date
from decimal import Decimal

import pytest

from finanzas import compras, db, grupos, instrumentos, precios, resumen

HOY = date(2026, 3, 15)  # la semana es del 9 al 15


@pytest.fixture
def conn(tmp_path):
    conn = db.conectar(str(tmp_path / "t.sqlite3"))
    yield conn
    conn.close()


def _instrumento(conn, nombre, comprado, precios_):
    id_ = instrumentos.anadir(conn, nombre, "cripto", "EUR")
    compras.anadir(conn, id_, comprado[0], comprado[1], comprado[2])
    for dia, p in precios_.items():
        precios.anadir(conn, id_, dia, p)
    return id_


def _dos_instrumentos(conn):
    _instrumento(conn, "Alfa", (date(2026, 3, 1), "10", "10"), {
        date(2026, 3, 1): "10", date(2026, 3, 8): "10", HOY: "11",
    })
    _instrumento(conn, "Beta", (date(2026, 3, 1), "10", "10"), {
        date(2026, 3, 1): "10", date(2026, 3, 8): "10", HOY: "10.5",
    })


def test_sin_datos(conn):
    assert resumen.semanal(conn, HOY) == {"vacio": True, "tipo": "semanal"}
    assert "últimos 7 días: todavía no hay datos" in resumen.texto(resumen.semanal(conn, HOY))


def test_ganancia_y_mejor_activo(conn):
    _dos_instrumentos(conn)
    d = resumen.semanal(conn, HOY)
    assert d["valor"] == Decimal("215")
    assert d["ganancia"] == Decimal("15")
    assert d["rentabilidad"] == Decimal("0.075")  # 15 sobre los 200 del principio
    assert d["aportado"] == 0
    assert d["grupos"] == [{"nombre": "Personal", "valor": Decimal("215")}]
    assert d["mejor"]["nombre"] == "Alfa"
    assert d["mejor"]["ganancia"] == Decimal("10")
    assert d["mejor"]["rentabilidad"] == Decimal("0.1")


def test_una_compra_de_la_semana_es_aportacion_no_ganancia(conn):
    _dos_instrumentos(conn)
    compras.anadir(conn, 1, date(2026, 3, 10), "10", "10")  # 100 más de Alfa, a precio de mercado
    d = resumen.semanal(conn, HOY)
    assert d["aportado"] == Decimal("100")
    assert d["valor"] == Decimal("325")  # 20 × 11 + 10 × 10,5
    assert d["ganancia"] == Decimal("25")  # 10 de lo que tenía + 10 de lo nuevo + 5 de Beta


def test_valor_por_grupo(conn):
    _dos_instrumentos(conn)
    pension = grupos.anadir(conn, "Pension")
    id_ = instrumentos.anadir(conn, "Plan", "cripto", "EUR")
    compras.anadir(conn, id_, date(2026, 3, 1), "1", "300", grupo_id=pension)
    precios.anadir(conn, id_, HOY, "300")
    d = resumen.semanal(conn, HOY)
    assert [(g["nombre"], g["valor"]) for g in d["grupos"]] == [
        ("Pension", Decimal("300")),
        ("Personal", Decimal("215")),
    ]


def test_texto(conn):
    _dos_instrumentos(conn)
    assert resumen.texto(resumen.semanal(conn, HOY)) == (
        "📊 Resumen de los últimos 7 días (9–15 mar)\n"
        "Patrimonio: 215 €\n"
        "  · Personal: 215 €\n"
        "Ganancia en 7 días: +15 € (+7,5 %)\n"
        "🏆 Mejor activo: Alfa +10,0 % (+10 €)"
    )


def test_formato_de_importes_negativos_y_miles():
    assert resumen._euros(Decimal("-1234.5"), True) == "-1.235 €"
    assert resumen._euros(Decimal("1234567")) == "1.234.567 €"
    assert resumen._porcentaje(Decimal("-0.0123")) == "-1,2 %"
    assert resumen._fechas(date(2026, 2, 27), date(2026, 3, 5)) == "27 feb–5 mar"


def test_mensual_son_los_ultimos_30_dias(conn):
    _dos_instrumentos(conn)  # 10 de cada uno a 10 el 1 de marzo; el 15 valen 11 y 10,5
    precios.anadir(conn, 1, date(2026, 3, 31), "12")
    precios.anadir(conn, 2, date(2026, 3, 31), "10")
    d = resumen.mensual(conn, date(2026, 3, 31))
    assert (d["desde"], d["hasta"]) == (date(2026, 3, 2), date(2026, 3, 31))
    assert d["valor"] == Decimal("220")
    assert d["aportado"] == 0  # las compras del 1 de marzo son el punto de partida
    assert d["ganancia"] == Decimal("20")
    assert d["rentabilidad"] == Decimal("0.1")
    assert d["mejor"]["nombre"] == "Alfa"
    t = resumen.texto(d)
    assert t.splitlines()[0] == "📅 Resumen de los últimos 30 días (2–31 mar)"
    assert "Ganancia en 30 días: +20 € (+10,0 %)" in t


def test_mensual_cruza_de_mes(conn):
    d = resumen.mensual(conn, date(2026, 4, 10))
    assert d == {"vacio": True, "tipo": "mensual"}
    _dos_instrumentos(conn)
    d = resumen.mensual(conn, date(2026, 4, 10))
    assert (d["desde"], d["hasta"]) == (date(2026, 3, 12), date(2026, 4, 10))
    assert resumen.texto(d).splitlines()[0] == "📅 Resumen de los últimos 30 días (12 mar–10 abr)"


def test_semanal_y_mensual_dan_el_mismo_patrimonio(conn):
    _dos_instrumentos(conn)
    s, m = resumen.semanal(conn, HOY), resumen.mensual(conn, HOY)
    assert s["hasta"] == m["hasta"] == HOY
    assert s["valor"] == m["valor"]
    assert s["grupos"] == m["grupos"]
    assert resumen.texto(m).splitlines()[1] == resumen.texto(s).splitlines()[1]  # Patrimonio


def test_diario_es_solo_hoy(conn):
    _dos_instrumentos(conn)
    d = resumen.diario(conn, HOY)
    assert d["desde"] == d["hasta"] == HOY
    t = resumen.texto(d)
    assert t.splitlines()[0] == "🌙 Resumen de hoy (15 mar)"
    assert "Ganancia hoy:" in t
    assert "últimos" not in t


def test_diario_sin_datos(conn):
    assert "Resumen de hoy: todavía no hay datos" in resumen.texto(resumen.diario(conn, HOY))
