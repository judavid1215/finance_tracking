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
    assert resumen.semanal(conn, HOY) == {"vacio": True}
    assert "todavía no hay datos" in resumen.texto(resumen.semanal(conn, HOY))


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
        "📊 Resumen semanal (9–15 mar)\n"
        "Patrimonio: 215 €\n"
        "  · Personal: 215 €\n"
        "Ganancia de la semana: +15 € (+7,5 %)\n"
        "🏆 Mejor activo: Alfa +10,0 % (+10 €)"
    )


def test_formato_de_importes_negativos_y_miles():
    assert resumen._euros(Decimal("-1234.5"), True) == "-1.235 €"
    assert resumen._euros(Decimal("1234567")) == "1.234.567 €"
    assert resumen._porcentaje(Decimal("-0.0123")) == "-1,2 %"
    assert resumen._fechas(date(2026, 2, 27), date(2026, 3, 5)) == "27 feb–5 mar"


def test_mensual_es_el_mes_natural_anterior(conn):
    _dos_instrumentos(conn)  # 10 de cada uno a 10 el 1 de marzo; el 8 vale 10, el 15 vale 11 y 10,5
    precios.anadir(conn, 1, date(2026, 3, 31), "12")
    precios.anadir(conn, 2, date(2026, 3, 31), "10")
    d = resumen.mensual(conn, date(2026, 4, 1))
    assert (d["desde"], d["hasta"]) == (date(2026, 3, 1), date(2026, 3, 31))
    assert d["valor"] == Decimal("220")
    assert d["aportado"] == Decimal("200")  # las dos compras del 1 de marzo
    assert d["ganancia"] == Decimal("20")
    assert d["mejor"]["nombre"] == "Alfa"
    assert resumen.texto(d).splitlines()[0] == "📅 Resumen mensual (marzo 2026)"
    assert "Ganancia del mes: +20 € (+10,0 %)" in resumen.texto(d)


def test_mensual_desde_enero_resume_diciembre(conn):
    assert resumen.mensual(conn, date(2026, 1, 1)) == {"vacio": True}
    _instrumento(conn, "Alfa", (date(2025, 12, 1), "10", "10"), {
        date(2025, 12, 1): "10", date(2025, 12, 31): "11",
    })
    d = resumen.mensual(conn, date(2026, 1, 1))
    assert (d["desde"], d["hasta"]) == (date(2025, 12, 1), date(2025, 12, 31))
    assert resumen.texto(d).splitlines()[0] == "📅 Resumen mensual (diciembre 2025)"
