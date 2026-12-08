import pytest

from finanzas import acceso, backup, db
from finanzas.web.app import crear_app

CLAVE = "una-clave-larga-1"


def test_hash_verifica_y_no_guarda_la_clave():
    h = acceso.hashear(CLAVE)
    assert CLAVE not in h
    assert acceso.verificar(CLAVE, h)
    assert not acceso.verificar("otra-clave-larga", h)


def test_misma_clave_da_hashes_distintos():
    assert acceso.hashear(CLAVE) != acceso.hashear(CLAVE)


def test_clave_corta_rechazada():
    with pytest.raises(ValueError):
        acceso.hashear("corta")


def test_hash_corrupto_no_verifica():
    assert not acceso.verificar(CLAVE, "basura")
    assert not acceso.verificar(CLAVE, "md5$1$2$3$a$b")


def test_limite_de_intentos():
    t = [0.0]
    lim = acceso.LimiteIntentos(maximo=3, ventana=100, reloj=lambda: t[0])
    for _ in range(3):
        assert not lim.bloqueado("ip")
        lim.fallo("ip")
    assert lim.bloqueado("ip")
    assert not lim.bloqueado("otra")
    t[0] = 101  # pasa la ventana
    assert not lim.bloqueado("ip")


def test_restantes_y_espera():
    t = [0.0]
    lim = acceso.LimiteIntentos(maximo=3, ventana=100, reloj=lambda: t[0])
    assert lim.estado("ip") == {"maximo": 3, "restantes": 3, "espera": 0}
    lim.fallo("ip")
    t[0] = 10
    lim.fallo("ip")
    assert lim.restantes("ip") == 1 and lim.espera("ip") == 0
    t[0] = 20
    lim.fallo("ip")
    assert lim.restantes("ip") == 0
    assert lim.espera("ip") == 80  # el primer fallo (t=0) caduca en t=100
    t[0] = 100
    assert lim.espera("ip") == 0 and lim.restantes("ip") == 1


def test_login_informa_de_intentos_y_espera(ruta):
    c = crear_app(ruta, secreto="s" * 32, limite=acceso.LimiteIntentos(maximo=3)).test_client()
    assert c.get("/api/sesion").get_json()["limite"]["restantes"] == 3
    r = _login(c, password="incorrecta-larga")
    assert r.status_code == 401 and r.get_json()["limite"]["restantes"] == 2
    _login(c, password="incorrecta-larga")
    r = _login(c, password="incorrecta-larga")
    assert r.get_json()["limite"] == {"maximo": 3, "restantes": 0, "espera": 300}
    r = _login(c)
    assert r.status_code == 429 and r.get_json()["limite"]["espera"] > 0
    assert c.get("/api/sesion").get_json()["limite"]["espera"] > 0


def test_acierto_borra_los_fallos():
    lim = acceso.LimiteIntentos(maximo=2)
    lim.fallo("ip")
    lim.acierto("ip")
    lim.fallo("ip")
    assert not lim.bloqueado("ip")


def test_secreto_se_crea_una_vez(tmp_path, monkeypatch):
    monkeypatch.delenv("FINANZAS_SECRETO", raising=False)
    ruta = tmp_path / "secreto.key"
    a = acceso.cargar_secreto(ruta)
    assert len(a) == 64 and acceso.cargar_secreto(ruta) == a


def test_secreto_del_entorno(tmp_path, monkeypatch):
    monkeypatch.setenv("FINANZAS_SECRETO", "desde-entorno")
    assert acceso.cargar_secreto(tmp_path / "x.key") == "desde-entorno"
    assert not (tmp_path / "x.key").exists()


@pytest.fixture
def ruta(tmp_path):
    r = tmp_path / "t.sqlite3"
    conn = db.conectar(r)
    assert acceso.guardar_usuario(conn, "juan", CLAVE) is True
    conn.close()
    return r


@pytest.fixture
def cliente(ruta):
    return crear_app(ruta, secreto="s" * 32).test_client()


def _login(c, usuario="juan", password=CLAVE):
    return c.post("/api/login", json={"usuario": usuario, "password": password})


def test_api_exige_sesion(cliente):
    assert cliente.get("/api/estado").status_code == 401
    assert cliente.get("/api/operaciones").status_code == 401
    assert cliente.post("/api/operaciones", json={}).status_code == 401
    sesion = cliente.get("/api/sesion").get_json()
    assert sesion["autenticado"] is False and sesion["usuario"] is None


def test_pagina_y_estaticos_siguen_publicos(cliente):
    assert cliente.get("/").status_code == 200
    assert cliente.get("/static/app.js").status_code == 200


def test_login_correcto_abre_la_api(cliente):
    r = _login(cliente)
    assert r.status_code == 200 and r.get_json()["usuario"] == "juan"
    assert cliente.get("/api/estado").status_code == 200
    sesion = cliente.get("/api/sesion").get_json()
    assert sesion["autenticado"] is True and sesion["usuario"] == "juan"


def test_cookie_httponly_y_samesite(cliente):
    cookie = _login(cliente).headers["Set-Cookie"]
    assert "HttpOnly" in cookie and "SameSite=Strict" in cookie


def test_login_incorrecto(cliente):
    assert _login(cliente, password="incorrecta-larga").status_code == 401
    assert _login(cliente, usuario="nadie").status_code == 401
    assert cliente.get("/api/estado").status_code == 401


def test_logout_cierra_la_sesion(cliente):
    _login(cliente)
    cliente.post("/api/logout")
    assert cliente.get("/api/estado").status_code == 401


def test_bloqueo_tras_varios_fallos(ruta):
    c = crear_app(ruta, secreto="s" * 32, limite=acceso.LimiteIntentos(maximo=3)).test_client()
    for _ in range(3):
        assert _login(c, password="incorrecta-larga").status_code == 401
    assert _login(c, password="incorrecta-larga").status_code == 429
    assert _login(c).status_code == 429  # ni siquiera la correcta, hasta que pase la ventana


def test_cambiar_la_clave_cierra_las_sesiones(cliente, ruta):
    _login(cliente)
    assert cliente.get("/api/estado").status_code == 200
    conn = db.conectar(ruta)
    assert acceso.guardar_usuario(conn, "juan", "otra-clave-larga-2") is False
    conn.close()
    assert cliente.get("/api/estado").status_code == 401


def test_cookie_falsificada_no_vale(cliente):
    with cliente.session_transaction() as s:
        s["usuario"], s["v"] = "juan", "0" * 16
    assert cliente.get("/api/estado").status_code == 401


def test_sin_secreto_no_se_pide_login(tmp_path):
    c = crear_app(tmp_path / "t.sqlite3").test_client()
    assert c.get("/api/estado").status_code == 200


def test_api_no_se_guarda_en_cache(cliente):
    _login(cliente)
    assert cliente.get("/api/estado").headers["Cache-Control"] == "no-store"
    assert cliente.get("/api/operaciones").headers["Cache-Control"] == "no-store"
    assert "no-store" not in (cliente.get("/").headers.get("Cache-Control") or "")


def test_login_se_registra_sin_la_contrasena(ruta, capsys):
    c = crear_app(ruta, secreto="s" * 32, limite=acceso.LimiteIntentos(maximo=2)).test_client()
    _login(c, password="secreta-incorrecta-1")
    _login(c, password="secreta-incorrecta-2")
    _login(c)  # bloqueada
    salida = capsys.readouterr().out
    assert "login fallido" in salida and "quedan 1 intentos" in salida
    assert "IP bloqueada" in salida and "login rechazado" in salida
    assert "secreta-incorrecta" not in salida and CLAVE not in salida


def test_cambiar_la_clave_cambia_la_huella_del_backup(ruta):
    conn = db.conectar(ruta)
    antes = backup.huella(conn)
    acceso.guardar_usuario(conn, "juan", "otra-clave-larga-2")
    assert backup.huella(conn) != antes
    conn.close()
