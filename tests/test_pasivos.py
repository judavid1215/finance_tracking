from datetime import date
from decimal import Decimal

import pytest

from finanzas import db, grupos, pasivos


@pytest.fixture
def conn(tmp_path):
    conn = db.conectar(str(tmp_path / "t.sqlite3"))
    yield conn
    conn.close()


@pytest.fixture
def grupo(conn):
    return grupos.por_defecto(conn)


def _cuotas(conn, pid):
    return conn.execute(
        "SELECT fecha, capital, intereses FROM pasivos_movimientos "
        "WHERE pasivo_id = ? AND tipo = 'Cuota' ORDER BY fecha",
        (pid,),
    ).fetchall()


def test_cuota_francesa_conocida():
    # 100.000 € al 3 % a 20 años: cuota de manual, 554,60 €
    assert pasivos.cuota_francesa(Decimal(100000), Decimal(3), 240) == Decimal("554.60")
    assert pasivos.cuota_francesa(Decimal(1200), Decimal(0), 12) == Decimal("100.00")


def test_sumar_meses_ajusta_fin_de_mes():
    assert pasivos.sumar_meses(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert pasivos.sumar_meses(date(2026, 1, 31), 2) == date(2026, 3, 31)
    assert pasivos.sumar_meses(date(2026, 11, 15), 3) == date(2027, 2, 15)


def test_prestamo_genera_una_cuota_por_mes_hasta_hoy(conn, grupo):
    pid = pasivos.anadir_prestamo(
        conn, "Personal", grupo, "12000", date(2026, 1, 10), "0", "1", hoy=date(2026, 4, 9)
    )
    assert [c["fecha"] for c in _cuotas(conn, pid)] == ["2026-02-10", "2026-03-10"]
    assert pasivos.saldo(conn, pid, date(2026, 4, 9)) == Decimal("10000.00")
    # Al pasar el tiempo se ponen al día, sin duplicar
    pasivos.sincronizar(conn, pid, date(2026, 4, 10))
    pasivos.sincronizar(conn, pid, date(2026, 4, 10))
    assert len(_cuotas(conn, pid)) == 3


def test_prestamo_se_amortiza_del_todo_y_el_interes_baja(conn, grupo):
    pid = pasivos.anadir_prestamo(
        conn, "Hipoteca", grupo, "100000", date(2020, 1, 15), "3", "20", hoy=date(2045, 1, 1)
    )
    cuotas = _cuotas(conn, pid)
    assert len(cuotas) == 240
    assert Decimal(cuotas[0]["intereses"]) == Decimal("250.00")  # 100.000 * 3 % / 12
    assert Decimal(cuotas[0]["capital"]) + Decimal(cuotas[0]["intereses"]) == Decimal("554.60")
    assert Decimal(cuotas[1]["intereses"]) < Decimal(cuotas[0]["intereses"])
    assert pasivos.saldo(conn, pid, date(2045, 1, 1)) == 0
    assert sum(Decimal(c["capital"]) for c in _cuotas(conn, pid)) == Decimal(100000)


def test_extraordinaria_reduce_plazo(conn, grupo):
    sin = pasivos.anadir_prestamo(
        conn, "A", grupo, "100000", date(2020, 1, 1), "3", "20", hoy=date(2050, 1, 1)
    )
    con = pasivos.anadir_prestamo(
        conn, "B", grupo, "100000", date(2020, 1, 1), "3", "20", hoy=date(2022, 1, 1)
    )
    pasivos.amortizar(conn, con, date(2022, 1, 15), "20000", "plazo", hoy=date(2050, 1, 1))
    cuotas = _cuotas(conn, con)
    assert len(cuotas) < len(_cuotas(conn, sin))  # termina antes
    # la cuota se mantiene (salvo la última)
    assert Decimal(cuotas[30]["capital"]) + Decimal(cuotas[30]["intereses"]) == Decimal("554.60")
    assert pasivos.saldo(conn, con, date(2050, 1, 1)) == 0


def test_extraordinaria_reduce_cuota(conn, grupo):
    pid = pasivos.anadir_prestamo(
        conn, "B", grupo, "100000", date(2020, 1, 1), "3", "20", hoy=date(2022, 1, 1)
    )
    pasivos.amortizar(conn, pid, date(2022, 1, 15), "20000", "cuota", hoy=date(2050, 1, 1))
    cuotas = _cuotas(conn, pid)
    assert len(cuotas) == 240  # mismo plazo
    cuota_nueva = Decimal(cuotas[100]["capital"]) + Decimal(cuotas[100]["intereses"])
    assert cuota_nueva < Decimal("554.60")


def test_amortizacion_mayor_que_el_saldo_o_antes_del_inicio(conn, grupo):
    pid = pasivos.anadir_prestamo(
        conn, "P", grupo, "1000", date(2026, 1, 1), "0", "1", hoy=date(2026, 3, 1)
    )
    with pytest.raises(ValueError, match="saldo"):
        pasivos.amortizar(conn, pid, date(2026, 3, 2), "5000", "plazo", hoy=date(2026, 3, 2))
    with pytest.raises(ValueError, match="anterior"):
        pasivos.amortizar(conn, pid, date(2025, 12, 1), "10", "plazo", hoy=date(2026, 3, 2))
    n = conn.execute("SELECT COUNT(*) FROM pasivos_movimientos WHERE tipo='Extraordinaria'").fetchone()[0]
    assert n == 0


def test_borrar_amortizacion_restaura_cuotas(conn, grupo):
    pid = pasivos.anadir_prestamo(
        conn, "P", grupo, "12000", date(2026, 1, 1), "0", "1", hoy=date(2026, 6, 1)
    )
    antes = [tuple(c) for c in _cuotas(conn, pid)]
    mid = pasivos.amortizar(conn, pid, date(2026, 3, 15), "3000", "cuota", hoy=date(2026, 6, 1))
    assert [tuple(c) for c in _cuotas(conn, pid)] != antes
    assert pasivos.borrar_amortizacion(conn, pid, mid, hoy=date(2026, 6, 1))
    assert [tuple(c) for c in _cuotas(conn, pid)] == antes


def test_interes_variable(conn, grupo):
    fijo = pasivos.anadir_prestamo(conn, "F", grupo, "1000", date(2026, 1, 1), "3", "1", hoy=date(2026, 3, 1))
    with pytest.raises(ValueError, match="variable"):
        pasivos.cambiar_interes(conn, fijo, date(2026, 2, 1), "4", hoy=date(2026, 3, 1))
    pid = pasivos.anadir_prestamo(
        conn, "V", grupo, "100000", date(2020, 1, 1), "2", "20", variable=True, hoy=date(2022, 1, 1)
    )
    antes = _cuotas(conn, pid)
    pasivos.cambiar_interes(conn, pid, date(2021, 1, 1), "4", hoy=date(2022, 1, 1))
    despues = _cuotas(conn, pid)
    assert tuple(despues[5]) == tuple(antes[5])  # antes del cambio, igual
    assert Decimal(despues[20]["intereses"]) > Decimal(antes[20]["intereses"])
    pasivos.sincronizar(conn, pid, date(2050, 1, 1))
    assert pasivos.saldo(conn, pid, date(2050, 1, 1)) == 0  # sigue acabando a su plazo
    assert len(_cuotas(conn, pid)) == 240
    assert pasivos.borrar_cambio_interes(conn, pid, date(2021, 1, 1), hoy=date(2022, 1, 1))


def test_pignoracion_importe_fijo_hasta_cerrarla(conn, grupo):
    pid = pasivos.anadir_pignoracion(conn, "Pignora", grupo, "5000", date(2026, 1, 1))
    assert pasivos.saldo(conn, pid, date(2025, 12, 31)) == 0
    assert pasivos.saldo(conn, pid, date(2030, 1, 1)) == Decimal(5000)
    assert not conn.execute("SELECT 1 FROM pasivos_movimientos").fetchall()
    pasivos.cerrar(conn, pid, date(2027, 6, 1), hoy=date(2030, 1, 1))
    assert pasivos.saldo(conn, pid, date(2027, 5, 31)) == Decimal(5000)
    assert pasivos.saldo(conn, pid, date(2027, 6, 1)) == 0
    pasivos.reabrir(conn, pid, hoy=date(2030, 1, 1))
    assert pasivos.saldo(conn, pid, date(2030, 1, 1)) == Decimal(5000)


def test_cerrar_prestamo_deja_de_generar_cuotas(conn, grupo):
    pid = pasivos.anadir_prestamo(conn, "P", grupo, "12000", date(2026, 1, 1), "0", "1", hoy=date(2026, 6, 1))
    pasivos.cerrar(conn, pid, date(2026, 3, 20), hoy=date(2026, 6, 1))
    assert len(_cuotas(conn, pid)) == 2
    assert pasivos.saldo(conn, pid, date(2026, 6, 1)) == 0


def test_listar_resumen(conn, grupo):
    pasivos.anadir_prestamo(conn, "Hipoteca", grupo, "100000", date(2020, 1, 15), "3", "20", hoy=date(2023, 1, 20))
    pasivos.anadir_pignoracion(conn, "Pignora", grupo, "5000", date(2026, 1, 1))
    h, p = pasivos.listar(conn, date(2023, 1, 20))
    assert h["nombre"] == "Hipoteca" and h["cuotas_pagadas"] == 36
    assert h["cuota"] == Decimal("554.60") and h["interes"] == Decimal(3)
    assert h["fin_estimado"] == date(2040, 1, 15)
    assert h["capital_pagado"] + h["saldo"] == Decimal(100000)
    assert h["intereses_pagados"] > 0
    assert p["saldo"] == 0 and p["tipo"] == "Pignoracion"  # aún no ha empezado


def test_validaciones(conn, grupo):
    with pytest.raises(ValueError, match="nombre"):
        pasivos.anadir_pignoracion(conn, " ", grupo, "1", date(2026, 1, 1))
    pasivos.anadir_pignoracion(conn, "X", grupo, "1", date(2026, 1, 1))
    with pytest.raises(ValueError, match="Ya existe"):
        pasivos.anadir_pignoracion(conn, "x", grupo, "1", date(2026, 1, 1))
    with pytest.raises(ValueError, match="grupo"):
        pasivos.anadir_pignoracion(conn, "Y", 999, "1", date(2026, 1, 1))
    with pytest.raises(ValueError, match="importe"):
        pasivos.anadir_prestamo(conn, "Z", grupo, "0", date(2026, 1, 1), "1", "1")


def test_grupo_con_pasivos_no_se_borra_salvo_con_operaciones(conn):
    g = grupos.anadir(conn, "Casa")
    pid = pasivos.anadir_pignoracion(conn, "P", g, "100", date(2026, 1, 1))
    with pytest.raises(ValueError, match="pasivos"):
        grupos.borrar(conn, g)
    assert grupos.borrar_con_operaciones(conn, g)
    assert conn.execute("SELECT COUNT(*) FROM pasivos WHERE id = ?", (pid,)).fetchone()[0] == 0


def test_listar_calendario_para_el_grafico(conn, grupo):
    pasivos.anadir_prestamo(conn, "H", grupo, "12000", date(2026, 1, 1), "0", "1", hoy=date(2026, 3, 15))
    (h,) = pasivos.listar(conn, date(2026, 3, 15))
    pagado = [c for c in h["calendario"] if c["pagado"]]
    previsto = [c for c in h["calendario"] if not c["pagado"]]
    assert len(pagado) == 2 and len(previsto) == 10
    assert sum(c["capital"] for c in h["calendario"]) == Decimal(12000)
    assert all(c["fecha"] > date(2026, 3, 15) for c in previsto)


def test_editar_amortizacion(conn, grupo):
    pid = pasivos.anadir_prestamo(
        conn, "P", grupo, "12000", date(2026, 1, 1), "0", "1", hoy=date(2026, 6, 1)
    )
    mid = pasivos.amortizar(conn, pid, date(2026, 3, 15), "3000", "plazo", hoy=date(2026, 6, 1))
    pasivos.editar_amortizacion(conn, pid, mid, date(2026, 4, 15), "2000", "cuota", hoy=date(2026, 6, 1))
    (h,) = pasivos.listar(conn, date(2026, 6, 1))
    extra = next(m for m in h["movimientos"] if m["tipo"] == "Extraordinaria")
    assert (extra["fecha"], extra["capital"], extra["modo"]) == (date(2026, 4, 15), Decimal(2000), "cuota")
    assert h["capital_pagado"] + h["saldo"] == Decimal(12000)
    # errores: no cambia nada
    for fecha, importe, texto in ((date(2025, 1, 1), "10", "anterior"), (date(2026, 4, 15), "99999", "saldo")):
        with pytest.raises(ValueError, match=texto):
            pasivos.editar_amortizacion(conn, pid, mid, fecha, importe, "plazo", hoy=date(2026, 6, 1))
    with pytest.raises(ValueError, match="No existe"):
        pasivos.editar_amortizacion(conn, pid, 9999, date(2026, 4, 15), "10", "plazo", hoy=date(2026, 6, 1))
    (h2,) = pasivos.listar(conn, date(2026, 6, 1))
    assert h2["saldo"] == h["saldo"]


def test_editar_prestamo_recalcula_todo_y_conserva_extraordinarias(conn, grupo):
    otro = grupos.anadir(conn, "Otro")
    pid = pasivos.anadir_prestamo(
        conn, "H", grupo, "100000", date(2020, 1, 1), "3", "20", variable=True, hoy=date(2023, 1, 1)
    )
    pasivos.cambiar_interes(conn, pid, date(2022, 1, 1), "4", hoy=date(2023, 1, 1))
    pasivos.amortizar(conn, pid, date(2022, 6, 15), "5000", "plazo", hoy=date(2023, 1, 1))
    pasivos.editar(
        conn, pid, "Hipoteca", otro, "120000", date(2020, 3, 1), date(2023, 1, 1),
        interes="2,5", anios="25", variable=True,
    )
    (h,) = pasivos.listar(conn, date(2023, 1, 1))
    assert (h["nombre"], h["grupo_id"], h["importe"], h["plazo_meses"]) == ("Hipoteca", otro, Decimal(120000), 300)
    assert h["fecha_inicio"] == date(2020, 3, 1)
    assert [i["interes"] for i in h["intereses_historial"]] == [Decimal("2.5"), Decimal(4)]
    cuotas = _cuotas(conn, pid)
    assert cuotas[0]["fecha"] == "2020-04-01"
    assert Decimal(cuotas[0]["intereses"]) == Decimal("250.00")  # 120.000 * 2,5 % / 12
    assert any(m["tipo"] == "Extraordinaria" for m in h["movimientos"])
    assert h["capital_pagado"] + h["saldo"] == Decimal(120000)


def test_editar_prestamo_validaciones_no_cambian_nada(conn, grupo):
    pid = pasivos.anadir_prestamo(
        conn, "H", grupo, "100000", date(2020, 1, 1), "3", "20", variable=True, hoy=date(2023, 1, 1)
    )
    pasivos.anadir_pignoracion(conn, "Otra", grupo, "10", date(2020, 1, 1))
    pasivos.cambiar_interes(conn, pid, date(2022, 1, 1), "4", hoy=date(2023, 1, 1))
    pasivos.amortizar(conn, pid, date(2022, 6, 15), "5000", "plazo", hoy=date(2023, 1, 1))
    antes = pasivos.listar(conn, date(2023, 1, 1))[0]
    base = dict(interes="3", anios="20", variable=True)
    casos = [
        ({"nombre": "otra"}, "Ya existe"),
        ({"fecha_inicio": date(2023, 1, 1)}, "anteriores"),  # extraordinaria y cambio de interés anteriores
        ({"importe": "1000"}, "superan"),  # la extraordinaria (5.000) supera el saldo
        ({"variable": False}, "fijo"),
        ({"anios": "0"}, "años"),
    ]
    for cambio, texto in casos:
        args = {"nombre": "H", "importe": "100000", "fecha_inicio": date(2020, 1, 1), **base, **cambio}
        with pytest.raises(ValueError, match=texto):
            pasivos.editar(conn, pid, args.pop("nombre"), grupo, args.pop("importe"), args.pop("fecha_inicio"),
                           date(2023, 1, 1), **args)
    despues = pasivos.listar(conn, date(2023, 1, 1))[0]
    assert despues == antes


def test_editar_pignoracion(conn, grupo):
    otro = grupos.anadir(conn, "Otro")
    pid = pasivos.anadir_pignoracion(conn, "P", grupo, "5000", date(2026, 1, 1))
    pasivos.editar(conn, pid, "Pignora 2", otro, "7000", date(2026, 2, 1), date(2026, 6, 1))
    (p,) = pasivos.listar(conn, date(2026, 6, 1))
    assert (p["nombre"], p["grupo_id"], p["importe"], p["saldo"]) == ("Pignora 2", otro, Decimal(7000), Decimal(7000))


def test_saldos_por_dia_y_grupo(conn, grupo):
    otro = grupos.anadir(conn, "Otro")
    pasivos.anadir_prestamo(conn, "Personal", grupo, "1200", date(2026, 1, 10), "0", "1", hoy=date(2026, 4, 9))
    pasivos.anadir_pignoracion(conn, "Pignorado", otro, "500", date(2026, 3, 1))
    todo, solo_otro = pasivos.saldos(conn), pasivos.saldos(conn, otro)
    assert todo(date(2026, 1, 9)) == Decimal(0)
    assert todo(date(2026, 1, 10)) == Decimal("1200.00")
    assert todo(date(2026, 3, 10)) == Decimal("1000.00") + Decimal(500)  # 2 cuotas pagadas
    assert solo_otro(date(2026, 2, 28)) == Decimal(0)
    assert solo_otro(date(2026, 3, 10)) == Decimal(500)
    # Coincide con saldo() de cada pasivo
    ids = [r[0] for r in conn.execute("SELECT id FROM pasivos")]
    assert todo(date(2026, 4, 9)) == sum(pasivos.saldo(conn, i, date(2026, 4, 9)) for i in ids)


def test_porcentaje_de_deuda_solo_afecta_a_mi_parte(conn, grupo):
    hoy = date(2024, 3, 15)
    pid = pasivos.anadir_prestamo(
        conn, "Hipoteca", grupo, "100000", date(2024, 1, 15), "3", "10", porcentaje="85", hoy=hoy
    )
    propio = pasivos.anadir_prestamo(conn, "Coche", grupo, "10000", date(2024, 1, 15), "3", "5", hoy=hoy)
    lista = {p["nombre"]: p for p in pasivos.listar(conn, hoy)}
    assert lista["Hipoteca"]["porcentaje"] == Decimal(85)
    assert lista["Coche"]["porcentaje"] == Decimal(100)
    # Las cifras del pasivo son las del banco (100 %)
    assert lista["Hipoteca"]["saldo"] == pasivos.saldo(conn, pid, hoy)
    deuda = pasivos.saldos(conn)(hoy)
    esperado = lista["Hipoteca"]["saldo"] * Decimal("0.85") + lista["Coche"]["saldo"]
    assert deuda == esperado
    pasivos.editar(conn, pid, "Hipoteca", grupo, "100000", date(2024, 1, 15), hoy,
                   interes="3", anios="10", porcentaje="")
    assert pasivos.saldos(conn)(hoy) == lista["Hipoteca"]["saldo"] + lista["Coche"]["saldo"]


def test_porcentaje_no_valido(conn, grupo):
    for malo in ("0", "-5", "101", "abc"):
        with pytest.raises(ValueError):
            pasivos.anadir_prestamo(conn, "X", grupo, "1000", date(2024, 1, 1), "3", "1", porcentaje=malo)


def test_cuadro_completo_pagado_y_previsto(conn, grupo):
    pid = pasivos.anadir_prestamo(
        conn, "Hipoteca", grupo, "100000", date(2020, 1, 15), "3", "20", hoy=date(2020, 6, 20)
    )
    c = pasivos.cuadro(conn, pid, date(2020, 6, 20))
    filas = c["filas"]
    assert len(filas) == 240
    assert [f["numero"] for f in filas[:2]] == [1, 2] and filas[-1]["numero"] == 240
    assert [f["pagada"] for f in filas].count(True) == 5  # febrero a junio
    assert filas[0]["cuota"] == Decimal("554.60") and filas[0]["intereses"] == Decimal("250.00")
    assert filas[-1]["saldo"] == 0
    assert c["total_capital"] == Decimal(100000)
    # El saldo baja fila a fila y cuadra con el de la base en lo ya pagado
    assert all(a["saldo"] > b["saldo"] for a, b in zip(filas, filas[1:]))
    assert filas[4]["saldo"] == pasivos.saldo(conn, pid, date(2020, 6, 20))


def test_cuadro_con_extraordinaria_y_cerrado(conn, grupo):
    pid = pasivos.anadir_prestamo(
        conn, "A", grupo, "100000", date(2020, 1, 1), "3", "20", hoy=date(2022, 1, 1)
    )
    pasivos.amortizar(conn, pid, date(2021, 6, 15), "20000", "plazo", hoy=date(2022, 1, 1))
    c = pasivos.cuadro(conn, pid, date(2022, 1, 1))
    extra = [f for f in c["filas"] if f["tipo"] == "Extraordinaria"]
    assert len(extra) == 1 and extra[0]["numero"] is None and extra[0]["pagada"]
    assert len(c["filas"]) < 241
    assert c["filas"][-1]["saldo"] == 0
    pasivos.cerrar(conn, pid, date(2022, 1, 1), hoy=date(2022, 1, 1))
    assert all(f["pagada"] for f in pasivos.cuadro(conn, pid, date(2022, 1, 1))["filas"])


def test_cuadro_solo_para_prestamos(conn, grupo):
    pid = pasivos.anadir_pignoracion(conn, "P", grupo, "5000", date(2025, 1, 1))
    with pytest.raises(ValueError):
        pasivos.cuadro(conn, pid, date(2025, 6, 1))
    with pytest.raises(ValueError):
        pasivos.cuadro(conn, 999, date(2025, 6, 1))
