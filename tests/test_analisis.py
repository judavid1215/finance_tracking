from datetime import date
from decimal import Decimal

import pytest

from finanzas import analisis, compras, db, divisas, envios_red, grupos, instrumentos, precios, ventas

HOY = date(2026, 3, 15)


@pytest.fixture
def conn(tmp_path):
    conn = db.conectar(str(tmp_path / "t.sqlite3"))
    yield conn
    conn.close()


def _inst(conn, nombre="Bitcoin", tipo="cripto", divisa="EUR"):
    ident = None
    if tipo == "fondo":  # un ISIN distinto por nombre
        ident = "ES" + "".join(f"{ord(c) % 10}" for c in nombre.ljust(10, "0"))[:10]
    elif tipo == "accion":
        ident = nombre.replace(" ", "")[:5]
    return instrumentos.anadir(conn, nombre, tipo, divisa, ident)


def D(x):
    return Decimal(x)


def test_sin_datos(conn):
    assert analisis.periodos(conn, hoy=HOY) == {"moneda": "EUR", "filas": []}
    id_ = _inst(conn)
    compras.anadir(conn, id_, date(2026, 1, 1), "1", "10")
    assert analisis.periodos(conn, hoy=HOY)["filas"] == []  # sin precios no hay días


def test_granularidad_desconocida(conn):
    with pytest.raises(ValueError):
        analisis.periodos(conn, "semana", hoy=HOY)


def test_solo_no_realizada_con_aportacion(conn):
    id_ = _inst(conn)
    compras.anadir(conn, id_, date(2026, 1, 10), "2", "10")  # 20 invertidos
    precios.anadir(conn, id_, date(2026, 1, 31), "15")  # valor 30
    precios.anadir(conn, id_, date(2026, 2, 28), "18")  # valor 36
    compras.anadir(conn, id_, date(2026, 2, 5), "1", "16")  # +16 -> 36 invertidos, 3 part.
    precios.anadir(conn, id_, date(2026, 3, 10), "20")  # valor 60
    r = analisis.periodos(conn, hoy=HOY)
    ene, feb, mar = r["filas"]
    assert [f["periodo"] for f in r["filas"]] == ["2026-01", "2026-02", "2026-03"]
    assert (ene["valor_inicio"], ene["valor_fin"], ene["aportado"]) == (D(0), D(30), D(20))
    assert ene["total"] == D(10)
    assert ene["rentabilidad"] == D("0.5")  # 10 sobre 20 aportados
    # febrero: ganancia 36-... valor 54 al cierre (3 x 18), invertido 36 -> no realizada 18; antes 10
    assert (feb["aportado"], feb["valor_inicio"], feb["valor_fin"]) == (D(16), D(30), D(54))
    assert feb["no_realizada"] == D(8)  # la compra de 16 no cuenta como ganancia
    assert feb["rentabilidad"] == D(8) / D(46)
    assert mar["total"] == D(6)  # 60 - 54
    assert mar["parcial"] is True and mar["fin"] == HOY
    assert feb["parcial"] is False


def test_venta_realiza_ganancia_sin_perderla(conn):
    id_ = _inst(conn)
    compras.anadir(conn, id_, date(2026, 1, 1), "2", "10")  # 20
    precios.anadir(conn, id_, date(2026, 1, 31), "15")  # no realizada 10
    ventas.anadir(conn, id_, date(2026, 2, 10), "1", "15", "1")  # ingreso 14, coste 10 -> +4
    precios.anadir(conn, id_, date(2026, 2, 28), "15")
    ene, feb, _ = analisis.periodos(conn, hoy=HOY)["filas"]
    assert ene["total"] == D(10)
    assert feb["vendido"] == D(14)
    assert feb["realizada"] == D(4)
    # queda 1 part. con coste 10 y valor 15: no realizada 5 (antes 10) -> delta -5
    assert feb["no_realizada"] == D(-5)
    # total: el precio no se movió ese mes, solo se paga la comisión de 1: 4 - 5 = -1
    assert feb["total"] == D(-1)


def test_comision_de_red_es_perdida_realizada(conn):
    id_ = _inst(conn)
    compras.anadir(conn, id_, date(2026, 1, 1), "1", "100")
    precios.anadir(conn, id_, date(2026, 1, 31), "100")
    envios_red.anadir(conn, id_, date(2026, 2, 1), "0.5", "0.1", "bc1q")
    precios.anadir(conn, id_, date(2026, 2, 28), "100")
    _, feb, _ = analisis.periodos(conn, hoy=HOY)["filas"]
    assert feb["realizada"] == D(-10)  # sale 0.1 de coste 100
    assert feb["vendido"] == D(0)
    assert feb["no_realizada"] == D(0)  # el coste medio no cambia y el precio tampoco
    assert feb["total"] == D(-10)


def test_anual(conn):
    id_ = _inst(conn)
    compras.anadir(conn, id_, date(2025, 11, 1), "1", "10")
    precios.anadir(conn, id_, date(2025, 12, 31), "12")
    precios.anadir(conn, id_, date(2026, 2, 1), "15")
    a25, a26 = analisis.periodos(conn, "anio", hoy=HOY)["filas"]
    assert (a25["periodo"], a25["total"], a25["parcial"]) == ("2025", D(2), False)
    assert (a26["periodo"], a26["total"], a26["parcial"]) == ("2026", D(3), True)


def test_filtros_por_grupo_tipo_e_instrumento(conn):
    pers = grupos.por_defecto(conn)
    pens = grupos.anadir(conn, "Pension")
    btc = _inst(conn, "Bitcoin", "cripto")
    eth = _inst(conn, "Ether", "cripto")
    fnd = _inst(conn, "Fondo X", "fondo")
    for i, p in ((btc, "10"), (eth, "10"), (fnd, "10")):
        compras.anadir(conn, i, date(2026, 1, 1), "1", p, grupo_id=pers if i != fnd else pens)
        precios.anadir(conn, i, date(2026, 1, 31), "12")
    total = analisis.periodos(conn, hoy=HOY)["filas"][0]["total"]
    assert total == D(6)
    assert analisis.periodos(conn, grupo_id=pens, hoy=HOY)["filas"][0]["total"] == D(2)
    assert analisis.periodos(conn, tipo="Cripto", hoy=HOY)["filas"][0]["total"] == D(4)
    assert analisis.periodos(conn, instrumento_id=eth, hoy=HOY)["filas"][0]["total"] == D(2)


def test_divisa_propia_y_euros(conn):
    usd = _inst(conn, "Acción US", "accion", "USD")
    compras.anadir(conn, usd, date(2026, 1, 1), "1", "100")
    precios.anadir(conn, usd, date(2026, 1, 31), "110")
    divisas.guardar(conn, "USD", date(2026, 1, 1), "0.5")
    divisas.guardar(conn, "USD", date(2026, 1, 31), "0.5")
    r = analisis.periodos(conn, instrumento_id=usd, hoy=HOY)
    assert (r["moneda"], r["filas"][0]["total"]) == ("USD", D(10))
    eur = _inst(conn, "Fondo", "fondo")
    compras.anadir(conn, eur, date(2026, 1, 1), "1", "100")
    precios.anadir(conn, eur, date(2026, 1, 31), "100")
    r = analisis.periodos(conn, hoy=HOY)  # mezcla: euros
    assert (r["moneda"], r["filas"][0]["total"]) == ("EUR", D(5))


def test_hijos_navegan_grupo_tipo_instrumento(conn):
    pers = grupos.por_defecto(conn)
    pens = grupos.anadir(conn, "Pension")
    btc = _inst(conn, "Bitcoin", "cripto")
    fnd = _inst(conn, "Fondo X", "fondo")
    compras.anadir(conn, btc, date(2026, 1, 1), "1", "10", grupo_id=pers)
    compras.anadir(conn, fnd, date(2026, 1, 1), "1", "10", grupo_id=pens)
    for i in (btc, fnd):
        precios.anadir(conn, i, date(2026, 1, 31), "12")
    n = analisis.hijos(conn, hoy=HOY)
    assert n["nivel"] == "grupo"
    assert [h["nombre"] for h in n["hijos"]] == ["Pension", "Personal"]
    n = analisis.hijos(conn, grupo_id=pers, hoy=HOY)
    assert (n["nivel"], [h["id"] for h in n["hijos"]]) == ("tipo", ["Cripto"])
    n = analisis.hijos(conn, grupo_id=pers, tipo="Cripto", hoy=HOY)
    assert n["nivel"] == "instrumento"
    assert [(h["id"], h["filas"][0]["total"]) for h in n["hijos"]] == [(btc, D(2))]


def test_flujo_neto_en_euros_sin_precios(conn):
    assert analisis.flujo(conn, hoy=HOY) == []
    id_ = _inst(conn)
    compras.anadir(conn, id_, date(2026, 1, 10), "2", "10")  # 20 entran
    compras.anadir(conn, id_, date(2026, 2, 5), "1", "16")  # 16 entran
    ventas.anadir(conn, id_, date(2026, 2, 10), "1", "15", "1")  # ingreso 14
    ene, feb, mar = analisis.flujo(conn, hoy=HOY)  # sin precios, igual sale
    assert [f["periodo"] for f in (ene, feb, mar)] == ["2026-01", "2026-02", "2026-03"]
    assert (ene["aportado"], ene["vendido"], ene["neto"]) == (D(20), D(0), D(20))
    assert (feb["aportado"], feb["vendido"], feb["neto"]) == (D(16), D(14), D(2))
    assert mar["neto"] == D(0) and mar["parcial"] and not feb["parcial"]
    anual = analisis.flujo(conn, "anio", hoy=HOY)
    assert [(f["periodo"], f["neto"]) for f in anual] == [("2026", D(22))]


def test_flujo_granularidad_desconocida(conn):
    with pytest.raises(ValueError):
        analisis.flujo(conn, "semana", hoy=HOY)


def test_desglose_reparte_flujo_y_rentabilidad_por_instrumento(conn):
    a = _inst(conn, "Bitcoin")
    b = _inst(conn, "Ether")
    compras.anadir(conn, a, date(2026, 1, 10), "2", "10")  # 20
    compras.anadir(conn, b, date(2026, 1, 12), "1", "30")  # 30
    precios.anadir(conn, a, date(2026, 1, 31), "15")  # +10
    precios.anadir(conn, b, date(2026, 1, 31), "27")  # -3
    r = analisis.desglose(conn, "2026-01", hoy=HOY)
    assert (r["periodo"], r["moneda"]) == ("2026-01", "EUR")
    por = {f["nombre"]: f for f in r["filas"]}
    assert (por["Bitcoin"]["aportado"], por["Bitcoin"]["neto"]) == (D(20), D(20))
    assert (por["Ether"]["aportado"], por["Ether"]["total"]) == (D(30), D(-3))
    assert por["Bitcoin"]["aporte"] == D("0.2") and por["Ether"]["aporte"] == D("-0.06")
    # los aportes suman la rentabilidad del conjunto
    total = analisis.periodos(conn, hoy=HOY)["filas"][0]["rentabilidad"]
    assert sum(f["aporte"] for f in r["filas"]) == total == D("0.14")
    # un periodo sin movimiento no trae filas, y uno mal escrito falla
    assert analisis.desglose(conn, "2025-05", hoy=HOY)["filas"] == []
    assert [f["nombre"] for f in analisis.desglose(conn, "2026", instrumento_id=b, hoy=HOY)["filas"]] == ["Ether"]
    with pytest.raises(ValueError):
        analisis.desglose(conn, "enero", hoy=HOY)
