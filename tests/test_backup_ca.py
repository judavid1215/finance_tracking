import io
import tarfile

import pytest

from finanzas import backup, backup_ca, cifrado
from tests.test_backup import CFG, FalsoDropbox


@pytest.fixture
def dropbox(monkeypatch):
    falso = FalsoDropbox()
    monkeypatch.setattr(backup, "_abrir", falso)
    return falso


@pytest.fixture
def ca(tmp_path):
    carpeta = tmp_path / "caddy_data" / "local"
    carpeta.mkdir(parents=True)
    (carpeta / "root.crt").write_bytes(b"CERT-RAIZ")
    (carpeta / "root.key").write_bytes(b"CLAVE-PRIVADA-SECRETA")
    (carpeta / "intermediate.crt").write_bytes(b"CERT-INTERMEDIO")
    (carpeta / "intermediate.key").write_bytes(b"CLAVE-INTERMEDIA")
    return carpeta


def test_empaquetado_es_determinista(ca):
    assert backup_ca.empaquetar(ca) == backup_ca.empaquetar(ca)


def test_carpeta_vacia_no_se_empaqueta(tmp_path):
    with pytest.raises(ValueError):
        backup_ca.empaquetar(tmp_path)


def test_subida_cifrada_y_sin_claves_en_claro(ca, tmp_path, dropbox):
    huella = tmp_path / "data" / "ca.huella"
    huella.parent.mkdir()
    res = backup_ca.subir(ca, huella, CFG)
    assert res["omitida"] is False
    subido = dropbox.ficheros[backup_ca.NOMBRE]
    assert cifrado.esta_cifrado(subido)
    assert b"CLAVE-PRIVADA-SECRETA" not in subido  # a Dropbox nunca llega en claro


def test_no_vuelve_a_subir_sin_cambios_y_si_con_cambios(ca, tmp_path, dropbox):
    huella = tmp_path / "ca.huella"
    backup_ca.subir(ca, huella, CFG)
    subidas = dropbox.peticiones.count(backup._CONTENIDO + "files/upload")
    assert backup_ca.subir(ca, huella, CFG)["omitida"] is True
    assert dropbox.peticiones.count(backup._CONTENIDO + "files/upload") == subidas
    assert backup_ca.subir(ca, huella, CFG, forzar=True)["omitida"] is False
    (ca / "root.crt").write_bytes(b"OTRO")
    assert backup_ca.subir(ca, huella, CFG)["omitida"] is False


def test_fallo_de_subida_no_guarda_la_huella(ca, tmp_path, monkeypatch):
    def roto(peticion):
        raise OSError("sin red")

    monkeypatch.setattr(backup, "_abrir", roto)
    huella = tmp_path / "ca.huella"
    with pytest.raises(OSError):
        backup_ca.subir(ca, huella, CFG)
    assert not huella.exists()  # se reintentará


def test_ida_y_vuelta(ca, tmp_path, dropbox):
    backup_ca.subir(ca, tmp_path / "h", CFG)
    destino = tmp_path / "nueva" / "local"
    nombres = backup_ca.restaurar(destino, CFG)
    assert nombres == ["intermediate.crt", "intermediate.key", "root.crt", "root.key"]
    for f in ca.iterdir():
        assert (destino / f.name).read_bytes() == f.read_bytes()


def test_restaurar_no_pisa_una_ca_existente(ca, tmp_path, dropbox):
    backup_ca.subir(ca, tmp_path / "h", CFG)
    with pytest.raises(ValueError, match="no se pisa"):
        backup_ca.restaurar(ca, CFG)
    (ca / "root.crt").write_bytes(b"ESTROPEADO")
    backup_ca.restaurar(ca, CFG, forzar=True)
    assert (ca / "root.crt").read_bytes() == b"CERT-RAIZ"


def test_restaurar_con_clave_equivocada(ca, tmp_path, dropbox):
    backup_ca.subir(ca, tmp_path / "h", CFG)
    with pytest.raises(cifrado.ClaveIncorrecta):
        backup_ca.restaurar(tmp_path / "x", {**CFG, "clave": "otra-clave-distinta-larga"})


def test_desempaquetar_rechaza_rutas_peligrosas():
    salida = io.BytesIO()
    with tarfile.open(fileobj=salida, mode="w") as tar:
        info = tarfile.TarInfo("../fuera.txt")
        info.size = 1
        tar.addfile(info, io.BytesIO(b"x"))
    with pytest.raises(ValueError):
        backup_ca.desempaquetar(salida.getvalue())


def test_la_copia_de_la_ca_no_se_mezcla_con_las_de_la_base(ca, tmp_path, dropbox):
    backup_ca.subir(ca, tmp_path / "h", CFG)
    assert backup.listar(CFG) == []  # ni se lista ni se poda como copia de la base
