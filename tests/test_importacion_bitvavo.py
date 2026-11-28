from datetime import date
from decimal import Decimal

import pytest

from finanzas import compras, db, envios_red, importacion_bitvavo, instrumentos, posicion

CABECERA = (
    "Timezone,Date,Time,Type,Currency,Amount,Quote Currency,Quote Price,"
    "Received / Paid Currency,Received / Paid Amount,Fee currency,Fee amount,Status,"
    "Transaction ID,Address"
)
# De más nuevo a más viejo, como en Bitvavo.
FILAS = [
    "Europe/Madrid,2026-02-13,10:21:46,withdrawal,BTC,-0.0024641300000000002,,,,,BTC,0.000019,"
    "Completed,w1,bc1qabc",
    "Europe/Madrid,2026-02-13,10:20:38.684,buy,BTC,0.0025,EUR,60000,EUR,-150.50,EUR,0.5,"
    "Completed,b2,",
    "Europe/Madrid,2026-02-13,10:20:06,deposit,EUR,150,,,,,EUR,1.5,Completed,d2,",
    "Europe/Madrid,2026-02-12,10:20:06,deposit,EUR,10,,,,,EUR,0,Completed,d1,ES96***61",
    "Europe/Madrid,2026-02-11,10:20:38.684,buy,BTC,0.001,EUR,50000,EUR,-50.10,EUR,0.1,"
    "Completed,b1,",
    "Europe/Madrid,2026-02-11,10:20:06,deposit,EUR,50,,,,,EUR,0.5,Completed,d0,",
    "Europe/Madrid,2026-02-10,10:20:06,deposit,EUR,50,,,,,EUR,9,Cancelled,dx,",
]


@pytest.fixture
def conn(tmp_path):
    conn = db.conectar(str(tmp_path / "t.sqlite3"))
    yield conn
    conn.close()


def escribir(tmp_path, filas=FILAS):
    ruta = tmp_path / "bitvavo.csv"
    ruta.write_text("\n".join([CABECERA, *filas]) + "\n", encoding="utf-8")
    return ruta


def importar(conn, ruta, grupo="Bitvavo"):
    plan = importacion_bitvavo.preparar(conn, ruta, grupo)
    importacion_bitvavo.aplicar(conn, plan)
    return plan


def test_la_comision_de_los_ingresos_se_suma_a_la_compra_posterior(conn, tmp_path):
    plan = importar(conn, escribir(tmp_path))
    assert plan["ignoradas"] == 1  # la fila Cancelled
    btc = importacion_bitvavo._instrumento(conn)
    assert (btc["nombre"], btc["tipo"], btc["divisa"], btc["identificador"]) == (
        "Bitcoin", "Cripto", "EUR", "BTC-EUR"
    )
    c1, c2 = compras.listar(conn, btc["id"])
    assert (c1["fecha"], c1["participaciones"], c1["precio"]) == (
        date(2026, 2, 11), Decimal("0.001"), Decimal("50000")
    )
    assert c1["comision"] == Decimal("0.6")  # 0.1 de Bitvavo + 0.5 del ingreso anterior
    assert c2["comision"] == Decimal("2.0")  # 0.5 + 1.5 (el ingreso de 0 no suma)
    assert c1["grupo"] == "Bitvavo"


def test_el_envio_se_guarda_con_su_comision_y_resta_de_la_posicion(conn, tmp_path):
    importar(conn, escribir(tmp_path))
    btc = importacion_bitvavo._instrumento(conn)
    [e] = envios_red.listar(conn, btc["id"])
    assert e["enviado"] == Decimal("0.00246413") and e["comision"] == Decimal("0.000019")
    assert e["direccion"] == "bc1qabc"
    assert posicion.calcular(conn, btc["id"])["participaciones"] == Decimal("0.003481")


def test_reimportar_no_duplica(conn, tmp_path):
    ruta = escribir(tmp_path)
    importar(conn, ruta)
    plan = importacion_bitvavo.preparar(conn, ruta, "Bitvavo")
    assert plan["compras"] == [] and plan["envios"] == [] and plan["repetidas"] == 3


def test_usa_el_bitcoin_que_ya_existe(conn, tmp_path):
    existente = instrumentos.anadir(conn, "Bitcoin", "Cripto", "EUR", "BTC-EUR")
    importar(conn, escribir(tmp_path))
    assert len(compras.listar(conn, existente)) == 2


def test_comision_de_ingresos_sin_compra_posterior_se_avisa(conn, tmp_path):
    filas = ["Europe/Madrid,2026-03-01,10:00:00,deposit,EUR,100,,,,,EUR,1,Completed,d9,", *FILAS]
    plan = importacion_bitvavo.preparar(conn, escribir(tmp_path, filas), "Bitvavo")
    assert plan["comision_ingresos_sin_compra"] == Decimal("1")


def test_un_tipo_no_soportado_no_escribe_nada(conn, tmp_path):
    filas = [*FILAS, "Europe/Madrid,2026-02-14,10:00:00,sell,BTC,0.001,EUR,60000,EUR,60,EUR,0,"
             "Completed,s1,"]
    with pytest.raises(ValueError, match="no soportado"):
        importar(conn, escribir(tmp_path, filas))
    assert instrumentos.listar(conn) == []


def test_un_envio_sin_compras_que_lo_cubran_deshace_todo(conn, tmp_path):
    filas = [FILAS[0]]  # solo el envío
    with pytest.raises(ValueError, match="comisión de red"):
        importar(conn, escribir(tmp_path, filas))
    assert instrumentos.listar(conn) == [] and envios_red.listar(conn) == []


def test_es_bitvavo(tmp_path):
    assert importacion_bitvavo.es_bitvavo(escribir(tmp_path))
    otro = tmp_path / "otro.csv"
    otro.write_text("a,b\n1,2\n", encoding="utf-8")
    assert not importacion_bitvavo.es_bitvavo(otro)
