from datetime import date

import pytest

from finanzas import compras, db, instrumentos, precios, telegram
from finanzas.web.app import crear_app


@pytest.fixture
def ruta(tmp_path):
    ruta = tmp_path / "t.sqlite3"
    conn = db.conectar(str(ruta))
    id_ = instrumentos.anadir(conn, "Alfa", "cripto", "EUR")
    compras.anadir(conn, id_, date(2026, 1, 1), "10", "10")
    precios.anadir(conn, id_, date(2026, 1, 1), "10")
    precios.anadir(conn, id_, date(2026, 1, 8), "11")
    conn.close()
    return ruta


def _cliente(ruta, **kw):
    return crear_app(ruta, hoy=lambda: date(2026, 1, 10), **kw).test_client()


def test_resumen_se_envia_por_telegram(ruta, monkeypatch):
    enviados = []
    monkeypatch.setattr(telegram, "enviar", lambda texto: enviados.append(texto))
    c = _cliente(ruta)
    r = c.post("/api/herramientas/resumen/semanal")
    assert r.status_code == 200
    assert enviados[0].startswith("📊 Resumen de los últimos 7 días")
    assert r.get_json()["texto"] == enviados[0]
    r = c.post("/api/herramientas/resumen/mensual")
    assert r.status_code == 200
    assert enviados[1].startswith("📅 Resumen de los últimos 30 días")
    r = c.post("/api/herramientas/resumen/diario")
    assert r.status_code == 200
    assert enviados[2].startswith("🌙 Resumen de hoy")


def test_resumen_tipo_desconocido(ruta):
    assert _cliente(ruta).post("/api/herramientas/resumen/anual").status_code == 404


def test_resumen_si_telegram_falla_lo_dice(ruta, monkeypatch):
    monkeypatch.setattr(telegram, "enviar", lambda texto: "No se pudo conectar con Telegram")
    r = _cliente(ruta).post("/api/herramientas/resumen/semanal")
    assert r.status_code == 502
    assert "No se pudo conectar" in r.get_json()["error"]


def test_resumen_dos_veces_seguidas_espera(ruta, monkeypatch):
    enviados = []
    monkeypatch.setattr(telegram, "enviar", lambda texto: enviados.append(texto))
    c = _cliente(ruta)
    assert c.post("/api/herramientas/resumen/semanal").status_code == 200
    assert c.post("/api/herramientas/resumen/semanal").status_code == 429
    assert len(enviados) == 1
    assert c.post("/api/herramientas/resumen/mensual").status_code == 200  # otro resumen


def test_copia_ahora(ruta):
    c = _cliente(ruta, copia_ahora=lambda: {"nombre": "finanzas-1.sqlite3.enc", "tamano": 2048})
    r = c.post("/api/herramientas/copia")
    assert r.get_json() == {"nombre": "finanzas-1.sqlite3.enc", "tamano": 2048}


def test_copia_ahora_no_disponible_o_con_error(ruta):
    assert _cliente(ruta).post("/api/herramientas/copia").status_code == 503

    def falla():
        raise ValueError("Dropbox no está configurado")

    r = _cliente(ruta, copia_ahora=falla).post("/api/herramientas/copia")
    assert r.status_code == 502
    assert "Dropbox no está configurado" in r.get_json()["error"]


def test_exigen_sesion_cuando_hay_login(ruta):
    c = crear_app(ruta, secreto="s" * 32).test_client()
    assert c.post("/api/herramientas/resumen/semanal").status_code == 401
    assert c.post("/api/herramientas/copia").status_code == 401

