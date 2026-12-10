import json
import re
from pathlib import Path

import pytest

from finanzas import acceso, db
from finanzas.web.app import crear_app

ESTATICOS = Path(__file__).parent.parent / "src" / "finanzas" / "web" / "static"


@pytest.fixture
def ruta(tmp_path):
    ruta = tmp_path / "t.sqlite3"
    conn = db.conectar(str(ruta))
    acceso.guardar_usuario(conn, "juan", "una-clave-larga-123")
    conn.close()
    return ruta


def test_manifest_en_la_raiz_con_su_tipo(ruta):
    c = crear_app(ruta, secreto="s" * 32).test_client()
    r = c.get("/manifest.webmanifest")  # público: el navegador lo pide sin sesión
    assert r.status_code == 200 and r.mimetype == "application/manifest+json"
    m = r.get_json()
    assert m["display"] == "standalone" and m["start_url"] == "/" and m["scope"] == "/"
    tamanos = {i["sizes"] for i in m["icons"]}
    assert {"192x192", "512x512"} <= tamanos


def test_iconos_del_manifest_existen_y_son_png(ruta):
    c = crear_app(ruta, secreto="s" * 32).test_client()
    for icono in json.loads((ESTATICOS / "manifest.webmanifest").read_text())["icons"]:
        r = c.get(icono["src"])
        assert r.status_code == 200 and r.data.startswith(b"\x89PNG"), icono["src"]
    assert c.get("/static/iconos/apple-touch-icon.png").status_code == 200


def test_service_worker_en_la_raiz_y_sin_cache(ruta):
    c = crear_app(ruta, secreto="s" * 32).test_client()
    r = c.get("/sw.js")
    assert r.status_code == 200 and "javascript" in r.mimetype
    assert r.headers["Cache-Control"] == "no-cache"


def test_service_worker_no_toca_la_api():
    codigo = (ESTATICOS / "sw.js").read_text(encoding="utf-8")
    # la API sale antes de cualquier respondWith: los datos nunca pasan por la caché del móvil
    assert codigo.index('startsWith("/api/")') < codigo.index("respondWith")


def test_la_pagina_enlaza_manifest_iconos_y_registro():
    html = (ESTATICOS / "index.html").read_text(encoding="utf-8")
    assert 'rel="manifest" href="/manifest.webmanifest"' in html
    assert 'rel="apple-touch-icon"' in html
    assert re.search(r'src="/static/pwa\.js"', html)
    assert "apple-mobile-web-app-capable" in html


def test_cookie_de_sesion_solo_https_detras_del_proxy(ruta):
    c = crear_app(ruta, secreto="s" * 32, detras_de_proxy=True).test_client()
    r = c.post("/api/login", json={"usuario": "juan", "password": "una-clave-larga-123"})
    cookie = r.headers["Set-Cookie"]
    assert "Secure" in cookie and "HttpOnly" in cookie and "SameSite=Strict" in cookie


def test_cookie_sin_secure_si_no_hay_proxy(ruta):
    c = crear_app(ruta, secreto="s" * 32).test_client()
    r = c.post("/api/login", json={"usuario": "juan", "password": "una-clave-larga-123"})
    assert "Secure" not in r.headers["Set-Cookie"]


def test_limite_de_intentos_usa_la_ip_real_detras_del_proxy(ruta):
    c = crear_app(ruta, secreto="s" * 32, detras_de_proxy=True).test_client()
    mala = {"usuario": "juan", "password": "mala"}
    for _ in range(5):
        c.post("/api/login", json=mala, headers={"X-Forwarded-For": "10.0.0.5"})
    bloqueada = c.post("/api/login", json=mala, headers={"X-Forwarded-For": "10.0.0.5"})
    otra = c.post("/api/login", json=mala, headers={"X-Forwarded-For": "10.0.0.6"})
    assert bloqueada.status_code == 429  # el dispositivo que falla se bloquea...
    assert otra.status_code == 401  # ...y otro dispositivo distinto no
