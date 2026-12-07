import json
import sqlite3
import urllib.parse
from datetime import UTC, datetime

import pytest

from finanzas import backup, cifrado, db

CFG = {"app_key": "clave", "refresh_token": "refresco", "clave": "clave-de-prueba-larga"}


class FalsoDropbox:
    """Simula lo justo de la API de Dropbox: carpeta en memoria y registro de peticiones."""

    def __init__(self):
        self.ficheros: dict[str, bytes] = {}
        self.peticiones: list[str] = []

    def __call__(self, peticion):
        url = peticion.full_url
        self.peticiones.append(url)
        if url == backup._TOKEN:
            datos = dict(urllib.parse.parse_qsl(peticion.data.decode()))
            if datos["grant_type"] == "authorization_code":
                return json.dumps({"access_token": "a", "refresh_token": "r"}).encode()
            assert datos["refresh_token"] == "refresco" and datos["client_id"] == "clave"
            return json.dumps({"access_token": "acceso"}).encode()
        assert peticion.get_header("Authorization") == "Bearer acceso"
        metodo = url.rsplit("2/", 1)[1]
        if metodo == "files/upload":
            arg = json.loads(peticion.get_header("Dropbox-api-arg"))
            self.ficheros[arg["path"].lstrip("/")] = peticion.data
            return b"{}"
        if metodo == "files/download":
            arg = json.loads(peticion.get_header("Dropbox-api-arg"))
            return self.ficheros[arg["path"].lstrip("/")]
        cuerpo = json.loads(peticion.data)
        if metodo == "files/list_folder":
            entradas = [
                {".tag": "file", "name": n, "size": len(d)} for n, d in self.ficheros.items()
            ]
            entradas.append({".tag": "folder", "name": "finanzas-otra"})
            entradas.append({".tag": "file", "name": "notas.txt", "size": 1})
            return json.dumps({"entries": entradas, "has_more": False}).encode()
        if metodo == "files/delete_v2":
            del self.ficheros[cuerpo["path"].lstrip("/")]
            return b"{}"
        raise AssertionError(metodo)


@pytest.fixture
def dropbox(monkeypatch):
    falso = FalsoDropbox()
    monkeypatch.setattr(backup, "_abrir", falso)
    return falso


@pytest.fixture
def base(tmp_path):
    ruta = tmp_path / "data" / "f.sqlite3"
    conn = db.conectar(ruta)
    conn.execute(
        "INSERT INTO instrumentos (nombre, tipo, divisa) VALUES ('Fondo A', 'Fondo', 'EUR')"
    )
    conn.commit()
    conn.close()
    return ruta


def _nombres(conn):
    return [f[0] for f in conn.execute("SELECT nombre FROM instrumentos")]


def test_copia_consistente_con_escritor_abierto(base, tmp_path):
    escritor = sqlite3.connect(base)
    escritor.execute("PRAGMA journal_mode=WAL")
    escritor.execute(
        "INSERT INTO instrumentos (nombre, tipo, divisa) VALUES ('Sin commit WAL', 'Fondo', 'EUR')"
    )
    escritor.commit()  # en el -wal, aún sin pasar al fichero principal
    destino = tmp_path / "copia.sqlite3"
    backup.copia_consistente(base, destino)
    escritor.close()
    copia = sqlite3.connect(destino)
    assert _nombres(copia) == ["Fondo A", "Sin commit WAL"]


def test_copia_de_base_inexistente(tmp_path):
    with pytest.raises(FileNotFoundError):
        backup.copia_consistente(tmp_path / "no.sqlite3", tmp_path / "x")


def test_subir_guarda_con_nombre_y_fecha(base, dropbox):
    ahora = datetime(2026, 11, 29, 10, 30, 5, tzinfo=UTC)
    res = backup.subir(base, CFG, ahora=ahora)
    assert res["nombre"] == "finanzas-20261129-103005.sqlite3.enc"
    assert res["borradas"] == []
    assert list(dropbox.ficheros) == [res["nombre"]]
    assert dropbox.ficheros[res["nombre"]].startswith(cifrado.MAGIA)
    assert b"SQLite format 3" not in dropbox.ficheros[res["nombre"]]


def test_subir_poda_las_mas_antiguas_y_no_toca_ajenas(base, dropbox):
    for dia in (1, 2, 3, 4):
        backup.subir(base, CFG, conservar=2, ahora=datetime(2026, 11, dia, tzinfo=UTC), forzar=True)
    assert sorted(dropbox.ficheros) == [
        "finanzas-20261103-000000.sqlite3.enc",
        "finanzas-20261104-000000.sqlite3.enc",
    ]


def test_conservar_menor_que_uno_se_rechaza(base, dropbox):
    with pytest.raises(ValueError):
        backup.subir(base, CFG, conservar=0)
    assert dropbox.ficheros == {}


def test_listar_ordena_y_filtra(dropbox):
    dropbox.ficheros = {
        "finanzas-20260101-000000.sqlite3": b"a",
        "finanzas-20260201-000000.sqlite3": b"bb",
    }
    assert [c["nombre"] for c in backup.listar(CFG)] == [
        "finanzas-20260201-000000.sqlite3",
        "finanzas-20260101-000000.sqlite3",
    ]


def test_restaurar_la_mas_reciente_guarda_la_anterior(base, dropbox):
    backup.subir(base, CFG, ahora=datetime(2026, 11, 1, tzinfo=UTC))
    conn = sqlite3.connect(base)
    conn.execute("INSERT INTO instrumentos (nombre, tipo, divisa) VALUES ('Nuevo', 'Fondo', 'EUR')")
    conn.commit()
    conn.close()
    res = backup.restaurar(base, CFG)
    assert res["nombre"] == "finanzas-20261101-000000.sqlite3.enc"
    assert _nombres(sqlite3.connect(base)) == ["Fondo A"]
    assert _nombres(sqlite3.connect(res["anterior"])) == ["Fondo A", "Nuevo"]


def test_restaurar_algo_corrupto_no_toca_la_base(base, dropbox):
    dropbox.ficheros["finanzas-20261101-000000.sqlite3"] = b"esto no es sqlite" * 100
    antes = base.read_bytes()
    with pytest.raises(sqlite3.DatabaseError):
        backup.restaurar(base, CFG)
    assert base.read_bytes() == antes
    assert not base.with_name(base.name + ".descarga").exists()


def test_restaurar_sin_copias(base, dropbox):
    with pytest.raises(ValueError, match="No hay copias"):
        backup.restaurar(base, CFG)


@pytest.mark.parametrize("nombre", ["../x.sqlite3", "otra.sqlite3", "finanzas-1.txt"])
def test_restaurar_rechaza_nombres_raros(base, dropbox, nombre):
    with pytest.raises(ValueError, match="no válido"):
        backup.restaurar(base, CFG, nombre)


def test_restaurar_en_base_que_no_existe(base, dropbox, tmp_path):
    backup.subir(base, CFG)
    nueva = tmp_path / "otra" / "f.sqlite3"
    res = backup.restaurar(nueva, CFG)
    assert res["anterior"] is None
    assert _nombres(sqlite3.connect(nueva)) == ["Fondo A"]


def test_autorizacion_pkce(dropbox):
    url, verificador = backup.iniciar_autorizacion("clave")
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))
    assert q["client_id"] == "clave" and q["token_access_type"] == "offline"
    assert q["code_challenge_method"] == "S256" and len(verificador) >= 43
    assert backup.canjear_codigo("clave", " abc \n", verificador) == "r"


def test_config_ida_y_vuelta_por_env(tmp_path, monkeypatch):
    monkeypatch.delenv("DROPBOX_APP_KEY", raising=False)
    monkeypatch.delenv("DROPBOX_REFRESH_TOKEN", raising=False)
    monkeypatch.delenv("FINANZAS_CLAVE", raising=False)
    with pytest.raises(ValueError, match="no está configurado"):
        backup.leer_config(tmp_path)
    (tmp_path / ".env").write_text("OTRA=1\nDROPBOX_APP_KEY = vieja\n")
    backup.guardar_config("clave", "refresco", tmp_path)
    with pytest.raises(ValueError, match="FINANZAS_CLAVE"):
        backup.leer_config(tmp_path)  # sin clave de cifrado no se sube nada
    with (tmp_path / ".env").open("a") as f:
        f.write("FINANZAS_CLAVE=" + CFG["clave"] + "\n")
    assert backup.leer_config(tmp_path) == CFG
    texto = (tmp_path / ".env").read_text()
    assert "OTRA=1" in texto and texto.count("DROPBOX_APP_KEY") == 1  # no duplica ni borra


@pytest.mark.parametrize(
    "contenido",
    ["DROPBOX_APP_KEY = abc123\n", "OTRA=1\nDROPBOX_APP_KEY='abc123' # mi app\n"],
)
def test_app_key_desde_env(tmp_path, monkeypatch, contenido):
    monkeypatch.delenv("DROPBOX_APP_KEY", raising=False)
    (tmp_path / ".env").write_text(contenido)
    assert backup.valor_de_entorno("DROPBOX_APP_KEY", tmp_path) == "abc123"


def test_app_key_sin_env(tmp_path, monkeypatch):
    monkeypatch.delenv("DROPBOX_APP_KEY", raising=False)
    assert backup.valor_de_entorno("DROPBOX_APP_KEY", tmp_path) is None
    monkeypatch.setenv("DROPBOX_APP_KEY", " xyz ")
    assert backup.valor_de_entorno("DROPBOX_APP_KEY", tmp_path) == "xyz"


def _sql(ruta, sql):
    conn = sqlite3.connect(ruta)
    conn.execute(sql)
    conn.commit()
    conn.close()


def test_no_sube_si_los_datos_no_han_cambiado(base, dropbox):
    assert backup.subir(base, CFG)["omitida"] is False
    subidas = len(dropbox.peticiones)
    assert backup.subir(base, CFG)["omitida"] is True
    assert len(dropbox.peticiones) == subidas  # ni una petición a Dropbox


def test_los_precios_no_cuentan_como_cambio(base, dropbox):
    backup.subir(base, CFG)
    _sql(base, "INSERT INTO precios (instrumento_id, fecha, precio) VALUES (1, '2026-01-02', '10')")
    _sql(base, "INSERT INTO tipos_cambio (divisa, fecha, tasa) VALUES ('USD', '2026-01-02', '0.9')")
    assert backup.subir(base, CFG)["omitida"] is True


def test_una_compra_nueva_si_cuenta(base, dropbox):
    backup.subir(base, CFG, ahora=datetime(2026, 11, 1, tzinfo=UTC))
    _sql(base, "INSERT INTO grupos (nombre) VALUES ('G')")
    sin = backup.subir(base, CFG, ahora=datetime(2026, 11, 2, tzinfo=UTC))
    assert sin["omitida"] is True  # un grupo nuevo no es una compra
    _sql(
        base,
        "INSERT INTO compras (instrumento_id, grupo_id, fecha, participaciones, precio) "
        "VALUES (1, 1, '2026-11-02', '1', '10')",
    )
    res = backup.subir(base, CFG, ahora=datetime(2026, 11, 3, tzinfo=UTC))
    assert res["omitida"] is False and len(dropbox.ficheros) == 2


def test_forzar_sube_aunque_no_haya_cambios(base, dropbox):
    backup.subir(base, CFG, ahora=datetime(2026, 11, 1, tzinfo=UTC))
    res = backup.subir(base, CFG, ahora=datetime(2026, 11, 2, tzinfo=UTC), forzar=True)
    assert res["omitida"] is False and len(dropbox.ficheros) == 2


def test_si_falla_la_subida_se_reintenta(base, dropbox, monkeypatch):
    def cae(peticion):
        if "files/upload" in peticion.full_url:
            raise OSError("sin red")
        return dropbox(peticion)

    monkeypatch.setattr(backup, "_abrir", cae)
    with pytest.raises(OSError):
        backup.subir(base, CFG)
    monkeypatch.setattr(backup, "_abrir", dropbox)
    assert backup.subir(base, CFG)["omitida"] is False


def test_restaurar_obliga_a_que_la_siguiente_copia_se_suba(base, dropbox):
    backup.subir(base, CFG, ahora=datetime(2026, 11, 1, tzinfo=UTC))
    backup.restaurar(base, CFG)
    assert backup.subir(base, CFG, ahora=datetime(2026, 11, 2, tzinfo=UTC))["omitida"] is False


def test_base_vacia(tmp_path, base):
    assert backup.base_vacia(tmp_path / "no-existe.sqlite3") is True
    (tmp_path / "cero.sqlite3").write_bytes(b"")
    assert backup.base_vacia(tmp_path / "cero.sqlite3") is True
    assert backup.base_vacia(base) is False  # tiene un instrumento
    (tmp_path / "rota.sqlite3").write_bytes(b"esto no es sqlite" * 100)
    assert backup.base_vacia(tmp_path / "rota.sqlite3") is False  # no se sustituye sola


def test_base_solo_con_precios_cuenta_como_vacia(tmp_path):
    ruta = tmp_path / "f.sqlite3"
    db.conectar(ruta).close()  # tablas creadas, sin datos tuyos
    assert backup.base_vacia(ruta) is True


def test_recuperar_si_falta_la_base(base, dropbox):
    backup.subir(base, CFG)
    base.unlink()
    res = backup.recuperar_si_vacia(base, CFG)
    assert res is not None
    assert _nombres(sqlite3.connect(base)) == ["Fondo A"]


def test_recuperar_si_esta_vacia_guarda_la_vacia_aparte(base, dropbox, tmp_path):
    backup.subir(base, CFG)
    vacia = tmp_path / "otra" / "f.sqlite3"
    db.conectar(vacia).close()
    res = backup.recuperar_si_vacia(vacia, CFG)
    assert _nombres(sqlite3.connect(vacia)) == ["Fondo A"]
    assert res["anterior"] is not None


def test_no_toca_una_base_con_datos(base, dropbox):
    backup.subir(base, CFG)
    _sql(base, "INSERT INTO grupos (nombre) VALUES ('X')")
    antes = base.read_bytes()
    assert backup.recuperar_si_vacia(base, CFG) is None
    assert base.read_bytes() == antes
    assert len(dropbox.peticiones) == 3  # token + upload + list de la subida, ninguna más


def test_recuperar_sin_copias_en_dropbox(tmp_path, dropbox):
    with pytest.raises(ValueError, match="No hay copias"):
        backup.recuperar_si_vacia(tmp_path / "f.sqlite3", CFG)


def test_restaurar_con_clave_equivocada_no_toca_la_base(base, dropbox):
    backup.subir(base, CFG)
    antes = base.read_bytes()
    with pytest.raises(cifrado.ClaveIncorrecta):
        backup.restaurar(base, {**CFG, "clave": "otra-clave-distinta"})
    assert base.read_bytes() == antes


def test_restaurar_copia_antigua_en_claro(base, dropbox, tmp_path):
    dropbox.ficheros["finanzas-20260101-000000.sqlite3"] = base.read_bytes()
    nueva = tmp_path / "x" / "f.sqlite3"
    backup.restaurar(nueva, CFG)
    assert _nombres(sqlite3.connect(nueva)) == ["Fondo A"]


def test_cifrado_ida_y_vuelta_y_manipulacion():
    c = cifrado.cifrar(b"datos", "frase-suficientemente-larga")
    assert cifrado.descifrar(c, "frase-suficientemente-larga") == b"datos"
    assert cifrado.cifrar(b"datos", "frase-suficientemente-larga") != c  # sal/nonce aleatorios
    with pytest.raises(cifrado.ClaveIncorrecta):
        cifrado.descifrar(c[:-1] + bytes([c[-1] ^ 1]), "frase-suficientemente-larga")
    with pytest.raises(ValueError, match="al menos"):
        cifrado.cifrar(b"x", "corta")
