import csv
import io
from datetime import date
from decimal import Decimal

import pytest

from finanzas import compras, db, envios_red, exportacion, grupos, importacion_propia, instrumentos, ventas
from finanzas.web.app import crear_app


@pytest.fixture
def conn(tmp_path):
    c = db.conectar(str(tmp_path / "t.sqlite3"))
    yield c
    c.close()


def _fondo(conn):
    i = instrumentos.anadir(conn, "Fidelity, MSCI World", "Fondo", "EUR", "IE00BYX5NX33", "0p0000.f")
    compras.anadir(conn, i, date(2026, 1, 10), "1.5", "100.25", "0.5")
    compras.anadir(conn, i, date(2026, 2, 1), "2", "110")
    ventas.anadir(conn, i, date(2026, 3, 1), "1", "120", "1")
    return i


def _btc(conn):
    i = instrumentos.anadir(conn, "Bitcoin", "Cripto", "EUR", "BTC-EUR")
    compras.anadir(conn, i, date(2026, 1, 1), "0.5", "40000", "10")
    envios_red.anadir(conn, i, date(2026, 1, 5), "0.1", "0.0001", "bc1qxyz")
    return i


def _guardar(tmp_path, texto, nombre="x.csv"):
    ruta = tmp_path / nombre
    ruta.write_text(texto, encoding="utf-8-sig", newline="")
    return ruta


def test_exportar_formato(conn):
    i = _fondo(conn)
    texto = exportacion.exportar(conn, i, grupos.por_defecto(conn))
    filas = list(csv.reader(io.StringIO(texto)))
    assert filas[0] == exportacion.COLUMNAS and "grupo" not in filas[0]
    assert filas[1] == [
        "2026-01-10", "Fidelity, MSCI World", "Fondo", "IE00BYX5NX33", "0P0000.F", "EUR",
        "compra", "1.5", "100.25", "0.5",
    ]
    assert [f[6] for f in filas[1:]] == ["compra", "compra", "venta"]


def test_exportar_envio_red_sin_precio_ni_direccion(conn):
    i = _btc(conn)
    filas = list(csv.reader(io.StringIO(exportacion.exportar(conn, i, grupos.por_defecto(conn)))))
    envio = filas[2]
    assert envio[6:] == ["envio_red", "0.1", "", "0.0001"]
    assert "direccion" not in filas[0] and "bc1qxyz" not in "".join(map(",".join, filas))


def test_exportar_solo_el_grupo_pedido_y_none_si_no_hay(conn):
    i = _fondo(conn)
    pension = grupos.anadir(conn, "Pension")
    assert exportacion.exportar(conn, i, pension) is None
    assert exportacion.exportar(conn, 999, pension) is None
    compras.anadir(conn, i, date(2026, 4, 1), "3", "130", grupo_id=pension)
    assert exportacion.exportar(conn, i, pension).count("\n") == 2  # cabecera + 1 operación


def test_nombre_fichero():
    assert exportacion.nombre_fichero("A/B: C", "Personal") == "A_B_ C - Personal.csv"


@pytest.mark.parametrize("crear", [_fondo, _btc])
def test_ida_y_vuelta_en_otro_grupo(conn, tmp_path, crear):
    i = crear(conn)
    original = exportacion.exportar(conn, i, grupos.por_defecto(conn))
    ruta = _guardar(tmp_path, original)
    assert importacion_propia.es_formato_propio(ruta)
    plan = importacion_propia.preparar(conn, ruta, "Pension")
    importacion_propia.aplicar(conn, plan)
    assert plan["grupo_creado"] is True
    pension = grupos.obtener_por_nombre(conn, "Pension")["id"]
    assert exportacion.exportar(conn, i, pension) == original  # mismas operaciones, mismo CSV


def test_importar_crea_el_instrumento_con_ticker(conn, tmp_path):
    texto = exportacion.exportar(conn, _fondo(conn), grupos.por_defecto(conn))
    nueva = db.conectar(str(tmp_path / "otra.sqlite3"))
    try:
        plan = importacion_propia.preparar(nueva, _guardar(tmp_path, texto), "Personal")
        assert plan["instrumentos"][0]["id"] is None
        importacion_propia.aplicar(nueva, plan)
        inst = instrumentos.listar(nueva)[0]
        assert (inst["nombre"], inst["tipo"], inst["identificador"], inst["ticker_yahoo"]) == (
            "Fidelity, MSCI World", "Fondo", "IE00BYX5NX33", "0P0000.F",
        )
        assert compras.listar(nueva)[0]["participaciones"] == Decimal("1.5")
    finally:
        nueva.close()


def test_duplicados_rechazan_todo(conn, tmp_path):
    i = _fondo(conn)
    ruta = _guardar(tmp_path, exportacion.exportar(conn, i, grupos.por_defecto(conn)))
    with pytest.raises(ValueError, match=r"3 operación\(es\) ya están.*líneas 2, 3, 4\)\nNo se importa nada"):
        importacion_propia.preparar(conn, ruta, "Personal")
    # solo una repetida entre otras nuevas: también se rechaza todo
    texto = exportacion.exportar(conn, i, grupos.por_defecto(conn)).splitlines()
    texto.append("2026-05-01,\"Fidelity, MSCI World\",Fondo,IE00BYX5NX33,0P0000.F,EUR,compra,1,100,0")
    antes = len(compras.listar(conn))
    with pytest.raises(ValueError):
        importacion_propia.preparar(conn, _guardar(tmp_path, "\n".join(texto), "y.csv"), "Personal")
    assert len(compras.listar(conn)) == antes


def test_errores_de_fila_se_listan_todos(conn, tmp_path):
    cab = ",".join(exportacion.COLUMNAS)
    texto = "\n".join(
        [
            cab,
            "2026/01/01,A,Fondo,IE00BYX5NX33,,EUR,compra,1,10,0",
            "2026-01-01,A,Fondo,IE00BYX5NX33,,EUR,regalo,1,10,0",
            "2026-01-01,A,Fondo,IE00BYX5NX33,,EUR,compra,-1,10,0",
            "2026-01-01,A,Fondo,IE00BYX5NX33,,EUR,envio_red,1,10,0",
            "2026-01-01,B,Fondo,IE00BYX5NX33,,EUR,compra,1,10,0",
        ]
    )
    with pytest.raises(ValueError) as e:
        importacion_propia.leer_csv(_guardar(tmp_path, texto))
    msg = str(e.value)
    for n in (2, 3, 4, 5, 6):
        assert f"línea {n}:" in msg


def test_venta_sin_compras_no_escribe_nada(conn, tmp_path):
    cab = ",".join(exportacion.COLUMNAS)
    texto = f"{cab}\n2026-01-01,Nuevo,Fondo,IE00BYX5NX33,,EUR,venta,1,10,0\n"
    plan = importacion_propia.preparar(conn, _guardar(tmp_path, texto), "Nuevo grupo")
    with pytest.raises(ValueError):
        importacion_propia.aplicar(conn, plan)
    assert instrumentos.listar(conn) == []
    assert grupos.obtener_por_nombre(conn, "Nuevo grupo") is None


def test_instrumento_existente_con_otro_tipo_se_rechaza(conn, tmp_path):
    instrumentos.anadir(conn, "X", "ETF", "EUR", "IE00BYX5NX33")
    cab = ",".join(exportacion.COLUMNAS)
    texto = f"{cab}\n2026-01-01,X,Fondo,IE00BYX5NX33,,EUR,compra,1,10,0\n"
    with pytest.raises(ValueError, match="ya existe como ETF"):
        importacion_propia.preparar(conn, _guardar(tmp_path, texto), "Personal")


def test_web_exportar_y_reimportar(tmp_path):
    ruta = tmp_path / "w.sqlite3"
    c = db.conectar(str(ruta))
    i = _fondo(c)
    g = grupos.por_defecto(c)
    c.close()
    cliente = crear_app(ruta).test_client()
    r = cliente.get(f"/api/instrumentos/{i}/exportar?grupo={g}")
    assert r.status_code == 200 and r.mimetype == "text/csv"
    assert "attachment" in r.headers["Content-Disposition"]
    assert cliente.get(f"/api/instrumentos/{i}/exportar").status_code == 400
    assert cliente.get(f"/api/instrumentos/{i}/exportar?grupo=999").status_code == 404

    def subir(url, grupo):
        return cliente.post(
            url, data={"archivo": (io.BytesIO(r.data), "x.csv"), "grupo": grupo}, content_type="multipart/form-data"
        )

    previa = subir("/api/importar/vista-previa", "Pension")
    assert previa.status_code == 200
    j = previa.get_json()
    assert j["formato"] == "propio" and len(j["instrumentos"]) == 1
    x = j["instrumentos"][0]
    assert x["existente"] is True
    assert (len(x["compras"]), len(x["ventas"]), len(x["envios"])) == (2, 1, 0)
    assert subir("/api/importar", "Pension").status_code == 201
    dup = subir("/api/importar", "Pension")  # reimportar en el mismo grupo: rechazado
    assert dup.status_code == 422 and b"ya est" in dup.data


def _acciones(conn):
    """Dos acciones con una sola compra, un fondo y una acción de otro grupo."""
    a = instrumentos.anadir(conn, "Zeta", "Accion", "USD", "ZZZ")
    b = instrumentos.anadir(conn, "Alfa", "Accion", "EUR", "AAA", "aaa.mc")
    compras.anadir(conn, a, date(2026, 1, 2), "3", "50")
    compras.anadir(conn, b, date(2026, 2, 3), "10", "7.5", "1")
    ventas.anadir(conn, b, date(2026, 3, 3), "4", "8")
    _fondo(conn)
    otra = instrumentos.anadir(conn, "Omega", "Accion", "EUR", "OOO")
    compras.anadir(conn, otra, date(2026, 1, 1), "1", "1", grupo_id=grupos.anadir(conn, "Pension"))
    return a, b


def test_exportar_tipo_solo_acciones_del_grupo_ordenadas(conn):
    _acciones(conn)
    texto = exportacion.exportar_tipo(conn, grupos.por_defecto(conn), "Accion")
    filas = list(csv.reader(io.StringIO(texto)))[1:]
    assert [(f[1], f[6]) for f in filas] == [("Alfa", "compra"), ("Alfa", "venta"), ("Zeta", "compra")]
    assert exportacion.exportar_tipo(conn, grupos.anadir(conn, "Vacío"), "Accion") is None


def test_ida_y_vuelta_de_varias_acciones(conn, tmp_path):
    _acciones(conn)
    original = exportacion.exportar_tipo(conn, grupos.por_defecto(conn), "Accion")
    plan = importacion_propia.preparar(conn, _guardar(tmp_path, original), "Nuevo")
    assert [p["nombre"] for p in plan["instrumentos"]] == ["Zeta", "Alfa"] or len(plan["instrumentos"]) == 2
    importacion_propia.aplicar(conn, plan)
    nuevo = grupos.obtener_por_nombre(conn, "Nuevo")["id"]
    assert exportacion.exportar_tipo(conn, nuevo, "Accion") == original
    assert importacion_propia.resumen(plan) == "2 instrumentos [Nuevo]: 2 compras, 1 ventas"


def test_varias_acciones_crea_los_instrumentos_en_otra_base(conn, tmp_path):
    _acciones(conn)
    texto = exportacion.exportar_tipo(conn, grupos.por_defecto(conn), "Accion")
    nueva = db.conectar(str(tmp_path / "n.sqlite3"))
    try:
        importacion_propia.aplicar(nueva, importacion_propia.preparar(nueva, _guardar(tmp_path, texto), "Personal"))
        assert sorted((i["nombre"], i["ticker_yahoo"]) for i in instrumentos.listar(nueva)) == [
            ("Alfa", "AAA.MC"), ("Zeta", None),
        ]
    finally:
        nueva.close()


def test_varias_acciones_un_duplicado_rechaza_todo(conn, tmp_path):
    a, _ = _acciones(conn)
    texto = exportacion.exportar_tipo(conn, grupos.por_defecto(conn), "Accion")
    ruta = _guardar(tmp_path, texto)
    compras.anadir(conn, a, date(2026, 1, 2), "3", "50", grupo_id=grupos.anadir(conn, "Otro"))
    antes = len(compras.listar(conn))
    with pytest.raises(ValueError, match=r"Zeta: 1 operación\(es\) ya están en el grupo Otro"):
        importacion_propia.preparar(conn, ruta, "Otro")
    assert len(compras.listar(conn)) == antes


def test_web_exportar_acciones_del_grupo(tmp_path):
    ruta = tmp_path / "w.sqlite3"
    c = db.conectar(str(ruta))
    _acciones(c)
    g = grupos.por_defecto(c)
    c.close()
    cliente = crear_app(ruta).test_client()
    r = cliente.get(f"/api/grupos/{g}/exportar?tipo=Accion")
    assert r.status_code == 200 and "Acciones" in r.headers["Content-Disposition"]
    assert r.data.decode("utf-8-sig").count("\n") == 4
    assert cliente.get(f"/api/grupos/{g}/exportar").status_code == 200  # Accion por defecto
    assert cliente.get(f"/api/grupos/{g}/exportar?tipo=Bono").status_code == 400
    assert cliente.get("/api/grupos/999/exportar").status_code == 404
