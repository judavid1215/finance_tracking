from datetime import date

import pytest

from finanzas import compras, db, grupos, instrumentos, precios
from finanzas.web.app import crear_app


@pytest.fixture
def cliente(tmp_path):
    ruta = tmp_path / "t.sqlite3"
    conn = db.conectar(str(ruta))
    a = instrumentos.anadir(conn, "Fondo A", "cripto", "EUR")
    b = instrumentos.anadir(conn, "Sin operaciones", "cripto", "EUR")
    pension = grupos.anadir(conn, "Pension")
    compras.anadir(conn, a, date(2026, 1, 1), "2", "10")
    compras.anadir(conn, a, date(2026, 1, 1), "1", "10", grupo_id=pension)
    for dia, precio in ((1, "10"), (5, "11"), (10, "12")):
        precios.anadir(conn, a, date(2026, 1, dia), precio)
    assert b
    conn.close()
    return crear_app(ruta, hoy=lambda: date(2026, 1, 10)).test_client()


def test_pagina_y_estaticos(cliente):
    assert b"<canvas" in cliente.get("/").data
    assert cliente.get("/static/app.js").status_code == 200


def test_opciones_solo_instrumentos_con_operaciones(cliente):
    o = cliente.get("/api/opciones").get_json()
    assert [i["nombre"] for i in o["instrumentos"]] == ["Fondo A"]
    pension = next(g["id"] for g in o["grupos"] if g["nombre"] == "Pension")
    personal = next(g["id"] for g in o["grupos"] if g["nombre"] == "Personal")
    assert sorted(o["instrumentos"][0]["grupos"]) == sorted([pension, personal])
    assert {g["nombre"] for g in o["grupos"]} == {"Personal", "Pension"}
    assert o["periodos"] == ["1D", "1S", "1M", "1A", "YTD", "MAX"]


def test_evolucion_total_y_por_grupo(cliente):
    r = cliente.get("/api/evolucion?periodo=max").get_json()
    assert r["periodo"] == "MAX" and r["desde"] == "2026-01-01" and r["hasta"] == "2026-01-10"
    assert r["divisa"] == "EUR"
    assert r["resumen"]["valor"] == 36.0  # 3 participaciones a 12
    assert r["resumen"]["ganancia"] == 6.0
    assert [p["fecha"] for p in r["puntos"]] == ["2026-01-01", "2026-01-05", "2026-01-10"]
    grupo = cliente.get("/api/opciones").get_json()["grupos"][0]  # Pension (orden alfabético)
    r = cliente.get(f"/api/evolucion?periodo=MAX&grupo={grupo['id']}").get_json()
    assert r["resumen"]["valor"] == 12.0


def test_evolucion_incluye_las_compras(cliente):
    r = cliente.get("/api/evolucion?periodo=MAX").get_json()
    assert r["aportaciones"] == [
        {"fecha": "2026-01-01", "importe": 30.0, "instrumentos": ["Fondo A"]}
    ]
    assert cliente.get("/api/evolucion?periodo=1S").get_json()["aportaciones"] == []


def test_periodo_recorta_y_ganancia_es_del_periodo(cliente):
    r = cliente.get("/api/evolucion?periodo=1S").get_json()  # corte 3 ene: base = 1 ene
    assert r["desde"] == "2026-01-05"
    assert r["resumen"]["ganancia"] == 6.0


def test_sin_datos_y_errores(cliente):
    r = cliente.get("/api/evolucion?periodo=1S&instrumento=999").get_json()
    assert r["puntos"] == [] and r["resumen"] is None
    assert cliente.get("/api/evolucion?periodo=2D").status_code == 400
    assert cliente.get("/api/evolucion?grupo=abc").status_code == 400
    assert cliente.get("/api/evolucion?grupo=todos&instrumento=").status_code == 200


def test_operaciones_arbol(cliente):
    g = cliente.get("/api/operaciones").get_json()["grupos"]
    assert [x["nombre"] for x in g] == ["Pension", "Personal"]  # también los grupos vacíos
    personal = next(x for x in g if x["nombre"] == "Personal")
    (fondo,) = personal["instrumentos"]  # "Sin operaciones" no aparece
    assert (fondo["nombre"], fondo["divisa"], fondo["tipo"]) == ("Fondo A", "EUR", "Cripto")
    assert fondo["operaciones"] == [
        {"tipo": "compra", "id": 1, "fecha": "2026-01-01", "participaciones": 2, "precio": 10, "comision": 0, "importe": 20}
    ]


def test_aportacion(cliente):
    r = cliente.get("/api/aportacion/1").get_json()  # 2 participaciones a 10 el 1 ene
    assert (r["instrumento"], r["grupo"], r["divisa"], r["aportado"]) == ("Fondo A", "Personal", "EUR", 20)
    assert [(p["fecha"], p["valor"]) for p in r["puntos"]] == [
        ("2026-01-01", 20), ("2026-01-05", 22), ("2026-01-10", 24)
    ]
    assert r["resumen"] == {"valor": 24, "ganancia": 4, "rentabilidad": pytest.approx(0.2)}
    assert r["hermanas"] == [{"id": 1, "fecha": "2026-01-01", "importe": 20}]
    assert cliente.get("/api/aportacion/999").status_code == 404


def test_estado_sin_actualizaciones(cliente):
    assert cliente.get("/api/estado").get_json() == {"actualizado": None}


def test_estado_con_hora(tmp_path):
    app = crear_app(tmp_path / "t.sqlite3", actualizado=lambda: "2026-01-10T14:32:00+00:00")
    assert app.test_client().get("/api/estado").get_json() == {"actualizado": "2026-01-10T14:32:00+00:00"}


def _ids(cliente):
    arbol = cliente.get("/api/operaciones").get_json()["grupos"]
    personal = next(g for g in arbol if g["nombre"] == "Personal")
    return personal["id"], personal["instrumentos"][0]["id"]


def test_anadir_y_borrar_compra(cliente):
    grupo, inst = _ids(cliente)
    cuerpo = {"tipo": "compra", "instrumento": inst, "grupo": grupo, "fecha": "2026-01-08",
              "participaciones": "1,5", "precio": "11.5", "comision": "0.25"}
    r = cliente.post("/api/operaciones", json=cuerpo)
    assert r.status_code == 201
    nuevo = r.get_json()["id"]

    def ops():
        arbol = cliente.get("/api/operaciones").get_json()["grupos"]
        return next(g for g in arbol if g["id"] == grupo)["instrumentos"][0]["operaciones"]

    op = next(o for o in ops() if o["id"] == nuevo and o["tipo"] == "compra")
    assert op["participaciones"] == 1.5 and op["comision"] == 0.25
    assert cliente.delete(f"/api/operaciones/compra/{nuevo}").status_code == 204
    assert all(not (o["id"] == nuevo and o["tipo"] == "compra") for o in ops())
    assert cliente.delete(f"/api/operaciones/compra/{nuevo}").status_code == 404


def test_venta_y_errores_al_escribir(cliente):
    grupo, inst = _ids(cliente)
    base = {"tipo": "venta", "instrumento": inst, "grupo": grupo, "fecha": "2026-01-09", "precio": "12"}
    assert cliente.post("/api/operaciones", json={**base, "participaciones": "100"}).status_code == 422
    ok = cliente.post("/api/operaciones", json={**base, "participaciones": "1"})
    assert ok.status_code == 201
    assert cliente.post("/api/operaciones", json={**base, "tipo": "x"}).status_code == 400
    assert cliente.post("/api/operaciones", json={**base, "fecha": "hoy"}).status_code == 400
    assert cliente.post("/api/operaciones", json={**base, "participaciones": "-1"}).status_code == 422
    assert cliente.post("/api/operaciones", json={**base, "participaciones": "1", "instrumento": 999}).status_code == 422
    assert cliente.delete(f"/api/operaciones/venta/{ok.get_json()['id']}").status_code == 204


def test_borrar_compra_que_deja_venta_sin_cubrir(cliente):
    grupo, inst = _ids(cliente)
    v = {"tipo": "venta", "instrumento": inst, "grupo": grupo, "fecha": "2026-01-09",
         "participaciones": "2", "precio": "12"}
    assert cliente.post("/api/operaciones", json=v).status_code == 201
    compra = next(o for o in cliente.get("/api/operaciones").get_json()["grupos"]
                  if o["id"] == grupo)["instrumentos"][0]["operaciones"]
    id_compra = next(o["id"] for o in compra if o["tipo"] == "compra")
    assert cliente.delete(f"/api/operaciones/compra/{id_compra}").status_code == 422


def _ops(cliente, grupo):
    arbol = cliente.get("/api/operaciones").get_json()["grupos"]
    return next(g for g in arbol if g["id"] == grupo)["instrumentos"][0]["operaciones"]


def test_editar_compra(cliente):
    grupo, _ = _ids(cliente)
    compra = next(o for o in _ops(cliente, grupo) if o["tipo"] == "compra")
    cuerpo = {"fecha": "2026-01-02", "participaciones": "3,5", "precio": "9.5", "comision": "1"}
    assert cliente.put(f"/api/operaciones/compra/{compra['id']}", json=cuerpo).status_code == 204
    nueva = next(o for o in _ops(cliente, grupo) if o["tipo"] == "compra")
    assert (nueva["fecha"], nueva["participaciones"], nueva["precio"], nueva["comision"]) == (
        "2026-01-02", 3.5, 9.5, 1.0)
    assert cliente.put("/api/operaciones/compra/9999", json=cuerpo).status_code == 404
    assert cliente.put(f"/api/operaciones/compra/{compra['id']}", json={**cuerpo, "precio": "0"}).status_code == 422
    assert cliente.put(f"/api/operaciones/compra/{compra['id']}", json={**cuerpo, "fecha": "x"}).status_code == 400


def test_editar_que_deja_venta_sin_cubrir(cliente):
    grupo, inst = _ids(cliente)
    v = {"tipo": "venta", "instrumento": inst, "grupo": grupo, "fecha": "2026-01-09",
         "participaciones": "2", "precio": "12"}
    id_venta = cliente.post("/api/operaciones", json=v).get_json()["id"]
    compra = next(o for o in _ops(cliente, grupo) if o["tipo"] == "compra")
    # bajar la compra a 1 participación dejaría la venta de 2 sin cubrir
    r = cliente.put(f"/api/operaciones/compra/{compra['id']}",
                    json={"fecha": "2026-01-01", "participaciones": "1", "precio": "10"})
    assert r.status_code == 422
    assert next(o for o in _ops(cliente, grupo) if o["tipo"] == "compra")["participaciones"] == 2.0
    # y subir la venta por encima de lo comprado también se rechaza
    r = cliente.put(f"/api/operaciones/venta/{id_venta}",
                    json={"fecha": "2026-01-09", "participaciones": "5", "precio": "12"})
    assert r.status_code == 422
    ok = cliente.put(f"/api/operaciones/venta/{id_venta}",
                     json={"fecha": "2026-01-09", "participaciones": "1", "precio": "13"})
    assert ok.status_code == 204


CSV = (
    "Fecha de la orden;ISIN;Importe estimado;Nº de participaciones;Estado\n"
    "05/08/2026;IE00BYX5NX33;320 EUR;20;Finalizada\n"
    "04/06/2026;IE00BYX5NX33;100 EUR;10,5;Finalizada\n"
    "23/11/2026;IE00BYX5NX33;890 EUR;;En curso\n"
)


def _csv(texto=CSV, **campos):
    import io

    return {"archivo": (io.BytesIO(texto.encode("utf-8")), "ordenes.csv"), "grupo": "Pension", **campos}


def test_importar_csv_vista_previa_e_importacion(cliente):
    r = cliente.post("/api/importar/vista-previa", data=_csv())
    assert r.status_code == 200
    p = r.get_json()
    assert (p["isin"], p["divisa"], p["existente"], p["ya_importado"], p["ignoradas"]) == (
        "IE00BYX5NX33", "EUR", None, False, 1)
    assert [c["fecha"] for c in p["compras"]] == ["2026-06-04", "2026-08-05"]
    assert cliente.get("/api/operaciones").get_json()["grupos"][0]["instrumentos"][0]["nombre"] == "Fondo A"
    assert len(cliente.get("/api/operaciones").get_json()["grupos"][0]["instrumentos"]) == 1  # no guardó nada

    assert cliente.post("/api/importar", data=_csv()).status_code == 422  # falta el nombre
    ok = cliente.post("/api/importar", data=_csv(nombre="Fidelity", ticker_yahoo="abc.f"))
    assert ok.status_code == 201
    pension = next(g for g in cliente.get("/api/operaciones").get_json()["grupos"] if g["nombre"] == "Pension")
    nuevo = next(i for i in pension["instrumentos"] if i["nombre"] == "Fidelity")
    assert len(nuevo["operaciones"]) == 2
    # reimportar en el mismo grupo se rechaza; la vista previa lo avisa
    assert cliente.post("/api/importar/vista-previa", data=_csv()).get_json()["ya_importado"] is True
    assert cliente.post("/api/importar", data=_csv(nombre="Fidelity")).status_code == 422
    # en otro grupo, el instrumento ya existe y se reutiliza (el nombre enviado se ignora)
    otro = cliente.post("/api/importar", data=_csv(grupo="Nuevo", nombre="Otro"))
    assert otro.status_code == 201 and "Fidelity" in otro.get_json()["resumen"]


def test_importar_csv_errores(cliente):
    assert cliente.post("/api/importar/vista-previa", data={"grupo": "Pension"}).status_code == 400
    malo = CSV.replace("320 EUR", "320")
    assert cliente.post("/api/importar/vista-previa", data=_csv(malo)).status_code == 422
    mezcla = CSV.replace("04/06/2026;IE00BYX5NX33", "04/06/2026;IE000ZYRH0Q7")
    assert cliente.post("/api/importar/vista-previa", data=_csv(mezcla)).status_code == 422


def test_borrar_instrumento_entero(cliente):
    grupo, inst = _ids(cliente)
    assert cliente.delete(f"/api/instrumentos/{inst}").status_code == 204
    assert all(i["id"] != inst for g in cliente.get("/api/operaciones").get_json()["grupos"]
               for i in g["instrumentos"])
    assert cliente.delete(f"/api/instrumentos/{inst}").status_code == 404


def test_importar_csv_actualiza_precios_despues(tmp_path):
    ruta = tmp_path / "t.sqlite3"
    db.conectar(str(ruta)).close()
    llamadas = []
    c = crear_app(ruta, tras_importar=lambda: llamadas.append(1)).test_client()
    assert c.post("/api/importar", data=_csv(nombre="X")).status_code == 201
    assert llamadas == [1]
    assert c.post("/api/importar", data=_csv(nombre="X")).status_code == 422  # ya importado
    assert llamadas == [1]  # si falla no se actualiza


def test_operaciones_lanzan_la_copia_solo_si_salen_bien(tmp_path):
    ruta = tmp_path / "t.sqlite3"
    conn = db.conectar(str(ruta))
    inst = instrumentos.anadir(conn, "Fondo A", "cripto", "EUR")
    grupo = grupos.anadir(conn, "Pension")
    conn.close()
    llamadas = []
    c = crear_app(ruta, tras_operacion=lambda: llamadas.append(1)).test_client()
    cuerpo = {"tipo": "compra", "instrumento": inst, "grupo": grupo, "fecha": "2026-01-08",
              "participaciones": "2", "precio": "10"}

    assert c.post("/api/operaciones", json={**cuerpo, "participaciones": "-1"}).status_code == 422
    assert llamadas == []  # si falla no se copia

    nuevo = c.post("/api/operaciones", json=cuerpo).get_json()["id"]
    assert llamadas == [1]
    editar = {k: cuerpo[k] for k in ("fecha", "participaciones", "precio")}
    assert c.put(f"/api/operaciones/compra/{nuevo}", json={**editar, "precio": "11"}).status_code == 204
    assert llamadas == [1, 1]
    assert c.delete(f"/api/operaciones/compra/{nuevo}").status_code == 204
    assert llamadas == [1, 1, 1]
    assert c.delete(f"/api/operaciones/compra/{nuevo}").status_code == 404
    assert llamadas == [1, 1, 1]


def test_crear_y_borrar_grupo(cliente):
    r = cliente.post("/api/grupos", json={"nombre": "Nuevo"})
    assert r.status_code == 201
    nuevo = r.get_json()["id"]
    assert cliente.post("/api/grupos", json={"nombre": "Nuevo"}).status_code == 422
    assert cliente.post("/api/grupos", json={"nombre": "  "}).status_code == 422
    assert any(g["id"] == nuevo for g in cliente.get("/api/operaciones").get_json()["grupos"])
    grupo, _ = _ids(cliente)  # tiene operaciones: no se puede borrar
    assert cliente.delete(f"/api/grupos/{grupo}").status_code == 422
    assert cliente.delete(f"/api/grupos/{nuevo}").status_code == 204
    assert cliente.delete(f"/api/grupos/{nuevo}").status_code == 404


def test_crear_instrumento_plan_de_pensiones(cliente):
    r = cliente.post(
        "/api/instrumentos",
        json={"nombre": "Plan", "tipo": "Plan_pensiones", "divisa": "eur",
              "identificador": "n5396", "ticker_yahoo": "0p0001lig7.f"},
    )
    assert r.status_code == 201
    d = r.get_json()
    assert (d["nombre"], d["tipo"], d["divisa"], d["creado"]) == ("Plan", "Plan_pensiones", "EUR", True)
    # mismo código DGS: se reutiliza, no se duplica
    r2 = cliente.post("/api/instrumentos", json={"nombre": "Otro", "tipo": "Plan_pensiones",
                                                  "divisa": "EUR", "identificador": "N5396"})
    assert r2.status_code == 200 and r2.get_json()["id"] == d["id"] and not r2.get_json()["creado"]


def test_reutilizar_instrumento_le_pone_el_ticker_de_yahoo(cliente, tmp_path):
    d = cliente.post("/api/instrumentos", json={"nombre": "Plan", "tipo": "Plan_pensiones",
                                                "divisa": "EUR", "identificador": "N5396"}).get_json()
    cliente.post("/api/instrumentos", json={"nombre": "", "tipo": "Plan_pensiones", "divisa": "EUR",
                                            "identificador": "N5396", "ticker_yahoo": "0P0001LIG7.F"})
    conn = db.conectar(str(tmp_path / "t.sqlite3"))
    try:
        assert instrumentos.obtener(conn, d["id"])["ticker_yahoo"] == "0P0001LIG7.F"
    finally:
        conn.close()


def test_editar_instrumento(cliente):
    a = cliente.post("/api/instrumentos", json={"nombre": "Oro", "tipo": "ETF", "divisa": "EUR",
                                                "identificador": "FR0013416716"}).get_json()
    cliente.post("/api/instrumentos", json={"nombre": "Otro", "tipo": "ETF", "divisa": "EUR",
                                            "identificador": "IE00B4L5Y983"})
    r = cliente.put(f"/api/instrumentos/{a['id']}",
                    json={"nombre": "Amundi Gold", "identificador": "FR0013416716", "ticker_yahoo": "gold.mi"})
    assert r.status_code == 204
    d = cliente.get(f"/api/instrumentos/{a['id']}").get_json()
    assert (d["nombre"], d["identificador"], d["ticker_yahoo"]) == ("Amundi Gold", "FR0013416716", "GOLD.MI")
    # ticker vacío lo quita; nombre repetido o inexistente se rechaza
    cliente.put(f"/api/instrumentos/{a['id']}", json={"ticker_yahoo": ""})
    assert cliente.get(f"/api/instrumentos/{a['id']}").get_json()["ticker_yahoo"] == ""
    assert cliente.put(f"/api/instrumentos/{a['id']}", json={"nombre": "Otro"}).status_code == 422
    assert cliente.put("/api/instrumentos/999", json={"nombre": "X"}).status_code == 404


def test_crear_instrumento_datos_invalidos(cliente):
    base = {"nombre": "X", "tipo": "Fondo", "divisa": "EUR", "identificador": "IE00B5BMR087"}
    assert cliente.post("/api/instrumentos", json={**base, "nombre": " "}).status_code == 422
    assert cliente.post("/api/instrumentos", json={**base, "identificador": ""}).status_code == 422
    assert cliente.post("/api/instrumentos", json={**base, "tipo": "Cosa"}).status_code == 422
    assert cliente.post("/api/instrumentos", json={**base, "divisa": "EURO"}).status_code == 422


def test_borrar_grupo_con_operaciones(cliente):
    grupo, inst = _ids(cliente)
    assert cliente.delete(f"/api/grupos/{grupo}").status_code == 422
    assert cliente.delete(f"/api/grupos/{grupo}?con_operaciones=1").status_code == 204
    arbol = cliente.get("/api/operaciones").get_json()["grupos"]
    assert all(g["id"] != grupo for g in arbol)
    assert any(i["id"] == inst for g in arbol for i in g["instrumentos"])  # sigue en el otro grupo


def test_evolucion_indica_la_divisa_de_la_serie(tmp_path):
    ruta = tmp_path / "usd.sqlite3"
    conn = db.conectar(str(ruta))
    nvda = instrumentos.anadir(conn, "NVIDIA", "accion", "USD", "NVDA")
    ibe = instrumentos.anadir(conn, "Iberdrola", "accion", "EUR", "IBE")
    for i in (nvda, ibe):
        compras.anadir(conn, i, date(2026, 1, 1), "1", "10")
        precios.anadir(conn, i, date(2026, 1, 1), "10")
    conn.execute("INSERT INTO tipos_cambio VALUES ('USD', '2026-01-01', '0.5')")
    conn.commit()
    conn.close()
    c = crear_app(ruta, hoy=lambda: date(2026, 1, 10)).test_client()
    solo = c.get(f"/api/evolucion?periodo=MAX&instrumento={nvda}").get_json()
    assert solo["divisa"] == "USD" and solo["resumen"]["valor"] == 10.0  # sin convertir
    todos = c.get("/api/evolucion?periodo=MAX").get_json()
    assert todos["divisa"] == "EUR" and todos["resumen"]["valor"] == 15.0  # 10*0.5 + 10


def test_mover_instrumento_de_grupo(cliente):
    o = cliente.get("/api/opciones").get_json()
    fondo = o["instrumentos"][0]["id"]
    pension = next(g["id"] for g in o["grupos"] if g["nombre"] == "Pension")
    personal = next(g["id"] for g in o["grupos"] if g["nombre"] == "Personal")
    antes = cliente.get(f"/api/evolucion?periodo=MAX&grupo={personal}").get_json()
    r = cliente.post(
        f"/api/instrumentos/{fondo}/mover", json={"origen": pension, "destino": personal}
    )
    assert r.status_code == 200 and r.get_json()["movidas"] >= 1
    arbol = cliente.get("/api/operaciones").get_json()["grupos"]
    por_nombre = {g["nombre"]: g["instrumentos"] for g in arbol}
    assert por_nombre["Pension"] == [] and len(por_nombre["Personal"]) == 1
    despues = cliente.get(f"/api/evolucion?periodo=MAX&grupo={personal}").get_json()
    assert despues["resumen"]["valor"] > antes["resumen"]["valor"]  # ahora suma lo de Pension


def test_mover_instrumento_rechaza_peticiones_invalidas(cliente):
    o = cliente.get("/api/opciones").get_json()
    fondo = o["instrumentos"][0]["id"]
    personal = next(g["id"] for g in o["grupos"] if g["nombre"] == "Personal")
    assert cliente.post(f"/api/instrumentos/{fondo}/mover", json={}).status_code == 400
    mismo = {"origen": personal, "destino": personal}
    assert cliente.post(f"/api/instrumentos/{fondo}/mover", json=mismo).status_code == 422
    inexistente = {"origen": personal, "destino": 999}
    assert cliente.post(f"/api/instrumentos/{fondo}/mover", json=inexistente).status_code == 422


def _csv_ibkr():
    cab = (
        '"CurrencyPrimary","FXRateToBase","AssetClass","Symbol","Description","Conid","ISIN",'
        '"TradeID","DateTime","TradeDate","Quantity","TradeMoney","IBCommission",'
        '"IBCommissionCurrency","NetCash","OrigTradePrice","Buy/Sell","IBOrderID","TransactionID"'
    )
    filas = [
        '"USD","1","STK","NVDA","NVIDIA CORP","1","US67066G1040","1","20260102;093000",'
        '"20260102","2","200","-0.5","USD","-200.5","0","BUY","7","9"',
        '"USD","1","CASH","EUR.USD","EUR.USD","1","","2","20260102;093000","20260102",'
        '"-1","-1","0","EUR","0","0","SELL","8","10"',
    ]
    return "\n".join([cab, *filas]).encode()


def test_importar_csv_de_ibkr_por_la_web(cliente):
    import io

    def subir(url):
        datos = {"archivo": (io.BytesIO(_csv_ibkr()), "ibkr.csv"), "grupo": "Interactive Brokers"}
        return cliente.post(url, data=datos, content_type="multipart/form-data")

    r = subir("/api/importar/vista-previa")
    previa = r.get_json()
    assert r.status_code == 200 and previa["formato"] == "ibkr"
    assert previa["operaciones"] == [
        {
            "fecha": "2026-01-02",
            "simbolo": "NVDA",
            "lado": "BUY",
            "participaciones": 2.0,
            "precio": 100.0,
            "divisa": "USD",
        }
    ]
    assert previa["nuevos"] == ["NVIDIA CORP"] and previa["ignoradas"] == 1
    assert subir("/api/importar").status_code == 201
    grupo = next(
        g for g in cliente.get("/api/operaciones").get_json()["grupos"]
        if g["nombre"] == "Interactive Brokers"
    )
    assert [i["nombre"] for i in grupo["instrumentos"]] == ["NVIDIA CORP"]
    otra = subir("/api/importar/vista-previa").get_json()  # reimportar: ya no hay nada nuevo
    assert otra["operaciones"] == [] and otra["repetidas"] == 1


def _csv_bitvavo() -> bytes:
    cab = (
        "Timezone,Date,Time,Type,Currency,Amount,Quote Currency,Quote Price,"
        "Received / Paid Currency,Received / Paid Amount,Fee currency,Fee amount,Status,"
        "Transaction ID,Address"
    )
    filas = [
        "Europe/Madrid,2026-02-02,12:14:16,withdrawal,BTC,-0.001,,,,,BTC,0.00001,Completed,w,bc1q",
        "Europe/Madrid,2026-02-01,19:48:12.701,buy,BTC,0.001,EUR,60000,EUR,-60.10,EUR,0.1,"
        "Completed,b,",
        "Europe/Madrid,2026-02-01,19:47:54,deposit,EUR,60,,,,,EUR,0.6,Completed,d,",
    ]
    return "\n".join([cab, *filas]).encode()


def test_importar_csv_de_bitvavo_por_la_web_exige_grupo(cliente):
    import io

    def subir(url, grupo="Cripto"):
        datos = {"archivo": (io.BytesIO(_csv_bitvavo()), "bitvavo.csv"), "grupo": grupo}
        return cliente.post(url, data=datos, content_type="multipart/form-data")

    assert subir("/api/importar/vista-previa", grupo="").status_code == 422  # sin grupo no se importa
    assert subir("/api/importar", grupo="").status_code == 422
    r = subir("/api/importar/vista-previa")
    previa = r.get_json()
    assert r.status_code == 200 and previa["formato"] == "bitvavo"
    assert previa["compras"] == [
        {"fecha": "2026-02-01", "participaciones": 0.001, "precio": 60000.0, "comision": 0.7}
    ]
    assert previa["envios"] == [{"fecha": "2026-02-02", "enviado": 0.001, "comision": 1e-05}]
    assert subir("/api/importar").status_code == 201
    grupos = cliente.get("/api/operaciones").get_json()["grupos"]
    assert [i["nombre"] for g in grupos if g["nombre"] == "Cripto" for i in g["instrumentos"]] == [
        "Bitcoin"
    ]
    otra = subir("/api/importar/vista-previa").get_json()
    assert otra["compras"] == [] and otra["envios"] == [] and otra["repetidas"] == 2


def test_evolucion_con_instrumento_trae_las_participaciones(cliente):
    o = cliente.get("/api/opciones").get_json()
    inst = o["instrumentos"][0]["id"]
    pension = next(g["id"] for g in o["grupos"] if g["nombre"] == "Pension")
    # todos los grupos: 2 + 1 participaciones
    r = cliente.get(f"/api/evolucion?periodo=MAX&instrumento={inst}").get_json()
    assert r["precio"]["participaciones"] == 3.0
    # solo el grupo Pension: 1
    r = cliente.get(f"/api/evolucion?periodo=MAX&instrumento={inst}&grupo={pension}").get_json()
    assert r["precio"]["participaciones"] == 1.0
    # sin instrumento concreto no hay precio ni participaciones
    assert cliente.get("/api/evolucion?periodo=MAX").get_json()["precio"] is None


def test_analisis_total_con_hijos_por_grupo(cliente):
    r = cliente.get("/api/analisis?granularidad=mes&hijos=1").get_json()
    assert (r["granularidad"], r["divisa"], r["nivel_hijos"]) == ("mes", "EUR", "grupo")
    [fila] = r["filas"]
    assert fila["periodo"] == "2026-01" and fila["parcial"] is True
    assert fila["inicio"] == "2026-01-01" and fila["total"] == pytest.approx(6.0)  # 3 part. x +2
    assert {h["nombre"]: h["filas"][0]["total"] for h in r["hijos"]} == {
        "Personal": pytest.approx(4.0),
        "Pension": pytest.approx(2.0),
    }


def test_analisis_navega_y_valida(cliente):
    g = next(g for g in cliente.get("/api/opciones").get_json()["grupos"] if g["nombre"] == "Pension")
    r = cliente.get(f"/api/analisis?grupo={g['id']}&hijos=1").get_json()
    assert (r["nivel_hijos"], [h["id"] for h in r["hijos"]]) == ("tipo", ["Cripto"])
    r = cliente.get(f"/api/analisis?grupo={g['id']}&tipo=Cripto&granularidad=anio&hijos=1").get_json()
    assert r["nivel_hijos"] == "instrumento" and r["filas"][0]["periodo"] == "2026"
    inst = r["hijos"][0]["id"]
    r = cliente.get(f"/api/analisis?instrumento={inst}&hijos=1").get_json()
    assert (r["nivel_hijos"], r["hijos"]) == (None, [])
    assert cliente.get("/api/analisis?granularidad=dia").status_code == 400
    assert cliente.get("/api/analisis?tipo=Oro").status_code == 400


def test_analisis_sin_hijos_por_defecto(cliente):
    r = cliente.get("/api/analisis").get_json()
    assert (r["nivel_hijos"], r["hijos"]) == (None, [])
    assert len(r["filas"]) == 1


def test_analisis_trae_el_flujo_en_euros(cliente):
    [f] = cliente.get("/api/analisis").get_json()["flujo"]
    assert f["periodo"] == "2026-01" and f["parcial"] is True
    assert f["neto"] == pytest.approx(f["aportado"] - f["vendido"])
    assert f["aportado"] > 0


def test_operaciones_trae_las_participaciones_que_quedan(cliente):
    r = cliente.get("/api/operaciones").get_json()
    por_grupo = {g["nombre"]: g for g in r["grupos"]}
    assert por_grupo["Personal"]["instrumentos"][0]["participaciones_actuales"] == "2"
    assert por_grupo["Pension"]["instrumentos"][0]["participaciones_actuales"] == "1"


def test_participaciones_que_quedan_tras_vender_todo(tmp_path):
    from finanzas import ventas

    ruta = tmp_path / "t.sqlite3"
    conn = db.conectar(str(ruta))
    a = instrumentos.anadir(conn, "Fondo A", "cripto", "EUR")
    compras.anadir(conn, a, date(2026, 1, 1), "0.317", "2680.55")
    compras.anadir(conn, a, date(2026, 1, 2), "0.1", "10")
    ventas.anadir(conn, a, date(2026, 1, 3), "0.417", "2695.146")
    conn.close()
    r = crear_app(ruta).test_client().get("/api/operaciones").get_json()
    assert r["grupos"][0]["instrumentos"][0]["participaciones_actuales"] == "0"


def test_api_pasivos_prestamo_y_pignoracion(cliente):
    g = cliente.get("/api/opciones").get_json()["grupos"][0]["id"]
    r = cliente.post("/api/pasivos", json={
        "tipo": "Prestamo", "nombre": "Hipoteca", "grupo": g, "importe": "100000",
        "fecha_inicio": "2025-07-10", "interes": "3", "anios": "20", "variable": True,
    })
    assert r.status_code == 201
    pid = r.get_json()["id"]
    r = cliente.post("/api/pasivos", json={
        "tipo": "Pignoracion", "nombre": "Pignora", "grupo": g, "importe": "5000",
        "fecha_inicio": "2025-01-01",
    })
    assert r.status_code == 201

    lista = cliente.get("/api/pasivos").get_json()["pasivos"]
    h = next(p for p in lista if p["nombre"] == "Hipoteca")
    assert h["cuotas_pagadas"] == 6 and h["cuota"] == 554.6 and h["variable"] is True
    assert 0 < h["saldo"] < 100000
    assert next(p for p in lista if p["nombre"] == "Pignora")["saldo"] == 5000

    assert cliente.post(f"/api/pasivos/{pid}/interes", json={"desde": "2025-12-01", "interes": "4"}).status_code == 204
    r = cliente.post(f"/api/pasivos/{pid}/extraordinaria", json={"fecha": "2026-01-05", "importe": "10000", "modo": "plazo"})
    assert r.status_code == 201
    r = cliente.post(f"/api/pasivos/{pid}/extraordinaria", json={"fecha": "2026-01-05", "importe": "999999", "modo": "plazo"})
    assert r.status_code == 422
    assert cliente.delete(f"/api/pasivos/{pid}/movimientos/99999").status_code == 404
    assert cliente.post(f"/api/pasivos/{pid}/cerrar", json={}).status_code == 204
    h = next(p for p in cliente.get("/api/pasivos").get_json()["pasivos"] if p["id"] == pid)
    assert h["saldo"] == 0
    assert cliente.post(f"/api/pasivos/{pid}/reabrir").status_code == 204
    assert cliente.delete(f"/api/pasivos/{pid}").status_code == 204
    assert cliente.delete(f"/api/pasivos/{pid}").status_code == 404


def test_api_pasivos_validacion(cliente):
    g = cliente.get("/api/opciones").get_json()["grupos"][0]["id"]
    assert cliente.post("/api/pasivos", json={"tipo": "X"}).status_code == 400
    r = cliente.post("/api/pasivos", json={"tipo": "Pignoracion", "nombre": "", "grupo": g, "importe": "1", "fecha_inicio": "2025-01-01"})
    assert r.status_code == 422


def test_api_editar_amortizacion(cliente):
    g = cliente.get("/api/opciones").get_json()["grupos"][0]["id"]
    pid = cliente.post("/api/pasivos", json={
        "tipo": "Prestamo", "nombre": "H", "grupo": g, "importe": "12000",
        "fecha_inicio": "2025-10-01", "interes": "0", "anios": "1",
    }).get_json()["id"]
    mid = cliente.post(f"/api/pasivos/{pid}/extraordinaria", json={"fecha": "2025-11-15", "importe": "1000", "modo": "plazo"}).get_json()["id"]
    url = f"/api/pasivos/{pid}/movimientos/{mid}"
    assert cliente.put(url, json={"fecha": "2025-12-01", "importe": "500", "modo": "cuota"}).status_code == 204
    assert cliente.put(url, json={"fecha": "2024-01-01", "importe": "500", "modo": "cuota"}).status_code == 422
    h = cliente.get("/api/pasivos").get_json()["pasivos"][0]
    extra = next(m for m in h["movimientos"] if m["tipo"] == "Extraordinaria")
    assert (extra["fecha"], extra["capital"], extra["modo"]) == ("2025-12-01", 500, "cuota")


def test_api_editar_pasivo(cliente):
    g = cliente.get("/api/opciones").get_json()["grupos"][0]["id"]
    pid = cliente.post("/api/pasivos", json={
        "tipo": "Prestamo", "nombre": "H", "grupo": g, "importe": "12000",
        "fecha_inicio": "2025-10-01", "interes": "0", "anios": "1",
    }).get_json()["id"]
    cuerpo = {"nombre": "Nuevo", "grupo": g, "importe": "24000", "fecha_inicio": "2025-10-01", "interes": "0", "anios": "2"}
    assert cliente.put(f"/api/pasivos/{pid}", json=cuerpo).status_code == 204
    h = cliente.get("/api/pasivos").get_json()["pasivos"][0]
    assert h["nombre"] == "Nuevo" and h["importe"] == 24000 and h["cuota"] == 1000
    assert cliente.put(f"/api/pasivos/{pid}", json={**cuerpo, "anios": "0"}).status_code == 422
    assert cliente.put(f"/api/pasivos/{pid}", json={**cuerpo, "fecha_inicio": "mal"}).status_code == 400


def test_evolucion_patrimonio_neto_con_pasivos(tmp_path):
    from finanzas import pasivos

    ruta = tmp_path / "t.sqlite3"
    conn = db.conectar(str(ruta))
    a = instrumentos.anadir(conn, "Fondo A", "cripto", "EUR")
    compras.anadir(conn, a, date(2026, 1, 1), "3", "10")
    for dia, precio in ((1, "10"), (10, "12")):
        precios.anadir(conn, a, date(2026, 1, dia), precio)
    pasivos.anadir_pignoracion(conn, "Garantia", grupos.por_defecto(conn), "10", date(2026, 1, 5))
    conn.close()
    cl = crear_app(ruta, hoy=lambda: date(2026, 1, 10)).test_client()
    r = cl.get("/api/evolucion?periodo=MAX").get_json()
    assert r["hay_deuda"] is True
    assert [(p["deuda"], p["neto"]) for p in r["puntos"]] == [(0.0, 30.0), (10.0, 26.0)]
    # Con un instrumento concreto no se restan pasivos
    r = cl.get(f"/api/evolucion?periodo=MAX&instrumento={a}").get_json()
    assert r["hay_deuda"] is False and r["puntos"][0]["neto"] is None


def test_analisis_desglose(cliente):
    r = cliente.get("/api/analisis/desglose?periodo=2026-01").get_json()
    assert (r["periodo"], r["divisa"]) == ("2026-01", "EUR")
    assert r["filas"] and sum(f["total"] for f in r["filas"]) == pytest.approx(6.0)
    assert cliente.get("/api/analisis/desglose?periodo=enero").status_code == 400
    assert cliente.get("/api/analisis/desglose?periodo=2026&tipo=Oro").status_code == 400


def test_api_pasivos_cuadro(cliente):
    g = cliente.get("/api/opciones").get_json()["grupos"][0]["id"]
    pid = cliente.post("/api/pasivos", json={
        "tipo": "Prestamo", "nombre": "Hipoteca", "grupo": g, "importe": "100000",
        "fecha_inicio": "2025-07-10", "interes": "3", "anios": "20",
    }).get_json()["id"]
    r = cliente.get(f"/api/pasivos/{pid}/cuadro")
    assert r.status_code == 200
    c = r.get_json()
    assert len(c["filas"]) == 240 and c["filas"][0]["cuota"] == 554.6
    assert c["filas"][-1]["saldo"] == 0
    assert cliente.get("/api/pasivos/9999/cuadro").status_code == 404
    pig = cliente.post("/api/pasivos", json={
        "tipo": "Pignoracion", "nombre": "P", "grupo": g, "importe": "5000", "fecha_inicio": "2025-01-01",
    }).get_json()["id"]
    assert cliente.get(f"/api/pasivos/{pig}/cuadro").status_code == 422


def test_api_pasivos_ingresos_y_activos(cliente):
    d = cliente.get("/api/pasivos").get_json()
    assert d["ingresos_mensuales"] is None and "todos" in d["activos"]
    assert cliente.put("/api/pasivos/ingresos", json={"importe": "2500,50"}).status_code == 204
    assert cliente.get("/api/pasivos").get_json()["ingresos_mensuales"] == 2500.5
    assert cliente.put("/api/pasivos/ingresos", json={"importe": "abc"}).status_code == 422
    assert cliente.put("/api/pasivos/ingresos", json={"importe": "-5"}).status_code == 422
    assert cliente.put("/api/pasivos/ingresos", json={"importe": ""}).status_code == 204
    assert cliente.get("/api/pasivos").get_json()["ingresos_mensuales"] is None


def test_api_pasivos_exportar_csv(cliente):
    g = cliente.get("/api/opciones").get_json()["grupos"][0]["id"]
    assert cliente.get("/api/pasivos/exportar").status_code == 404  # aún no hay pasivos
    pid = cliente.post("/api/pasivos", json={
        "tipo": "Prestamo", "nombre": "Hipoteca", "grupo": g, "importe": "100000",
        "fecha_inicio": "2025-07-10", "interes": "3", "anios": "20",
    }).get_json()["id"]
    pig = cliente.post("/api/pasivos", json={
        "tipo": "Pignoracion", "nombre": "Pignora", "grupo": g, "importe": "5000",
        "fecha_inicio": "2025-01-01",
    }).get_json()["id"]
    r = cliente.get("/api/pasivos/exportar")
    filas = r.get_data(as_text=True).lstrip("﻿").splitlines()
    assert r.mimetype == "text/csv" and len(filas) == 3 and filas[0].startswith("grupo,nombre,tipo")
    r = cliente.get(f"/api/pasivos/{pid}/exportar")
    filas = r.get_data(as_text=True).lstrip("﻿").splitlines()
    assert filas[0] == "numero,fecha,tipo,cuota,capital,intereses,saldo,estado"
    assert len(filas) == 241 and filas[-1].split(",")[6] == "0.00"  # 240 cuotas, saldo final 0
    assert filas[1].endswith("pagada") and filas[-1].endswith("prevista")
    assert cliente.get(f"/api/pasivos/{pig}/exportar").status_code == 422
    assert cliente.get("/api/pasivos/99999/exportar").status_code == 404
