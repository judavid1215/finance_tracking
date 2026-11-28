from datetime import date
from decimal import Decimal

import pytest

from finanzas import compras, db, envios_red, grupos, instrumentos, posicion


@pytest.fixture
def conn(tmp_path):
    conn = db.conectar(str(tmp_path / "t.sqlite3"))
    yield conn
    conn.close()


@pytest.fixture
def btc(conn):
    return instrumentos.anadir(conn, "Bitcoin", "Cripto", "EUR", "BTC-EUR")


def test_la_comision_de_red_resta_de_la_posicion_sin_cambiar_el_coste_medio(conn, btc):
    compras.anadir(conn, btc, date(2026, 1, 1), "0.01", "50000")
    envios_red.anadir(conn, btc, date(2026, 1, 2), "0.01", "0.0001", "bc1qxxx")
    pos = posicion.calcular(conn, btc)
    assert pos["participaciones"] == Decimal("0.0099")
    assert pos["invertido"] / pos["participaciones"] == Decimal("50000")
    [e] = envios_red.listar(conn)
    assert e["recibido"] == Decimal("0.0099") and e["instrumento"] == "Bitcoin"
    assert envios_red.total_comisiones(conn) == Decimal("0.0001")


def test_comision_cero_no_cambia_la_posicion(conn, btc):
    compras.anadir(conn, btc, date(2026, 1, 1), "0.01", "50000")
    envios_red.anadir(conn, btc, date(2026, 1, 2), "0.01", 0)
    assert posicion.calcular(conn, btc)["participaciones"] == Decimal("0.01")


def test_no_admite_comision_mayor_que_lo_enviado_ni_dejar_la_posicion_en_negativo(conn, btc):
    compras.anadir(conn, btc, date(2026, 1, 1), "0.01", "50000")
    with pytest.raises(ValueError):
        envios_red.anadir(conn, btc, date(2026, 1, 2), "0.001", "0.002")
    with pytest.raises(ValueError, match="comisión de red"):
        envios_red.anadir(conn, btc, date(2026, 1, 2), "0.02", "0.02")
    assert envios_red.listar(conn) == []  # nada se guardó


def test_borrar_grupo_e_instrumento_con_operaciones_incluye_los_envios(conn, btc):
    g, _ = grupos.obtener_o_crear(conn, "Bitvavo")
    compras.anadir(conn, btc, date(2026, 1, 1), "0.01", "50000", grupo_id=g)
    envios_red.anadir(conn, btc, date(2026, 1, 2), "0.01", "0.0001", grupo_id=g)
    with pytest.raises(ValueError):
        grupos.borrar(conn, g)
    assert grupos.borrar_con_operaciones(conn, g)
    assert envios_red.listar(conn) == []

    g, _ = grupos.obtener_o_crear(conn, "Otro")
    compras.anadir(conn, btc, date(2026, 1, 1), "0.01", "50000", grupo_id=g)
    envios_red.anadir(conn, btc, date(2026, 1, 2), "0.01", "0.0001", grupo_id=g)
    assert instrumentos.borrar_con_operaciones(conn, btc)
    assert envios_red.listar(conn) == []
