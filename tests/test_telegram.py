import json
import urllib.error

from finanzas import telegram


class Respuesta:
    def __init__(self, cuerpo):
        self.cuerpo = cuerpo

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self.cuerpo


def test_sin_configurar_no_envia(monkeypatch, tmp_path):
    monkeypatch.delenv("TELEGRAM_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    monkeypatch.setattr(telegram, "valor_de_entorno", lambda n: None)

    def no_debe_llamarse(*a, **k):
        raise AssertionError("no debería haber red")

    monkeypatch.setattr(telegram.urllib.request, "urlopen", no_debe_llamarse)
    assert telegram.avisar("hola") is False


def test_envia_solo_al_chat_configurado(monkeypatch):
    monkeypatch.setenv("TELEGRAM_TOKEN", "123:abc")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    vistas = []

    def falso(peticion, timeout):
        vistas.append(peticion)
        return Respuesta(b'{"ok": true}')

    monkeypatch.setattr(telegram.urllib.request, "urlopen", falso)
    assert telegram.avisar("hola") is True
    p = vistas[0]
    assert p.full_url == "https://api.telegram.org/bot123:abc/sendMessage"
    assert json.loads(p.data) == {"chat_id": "42", "text": "hola"}


def test_fallo_de_red_no_lanza(monkeypatch):
    monkeypatch.setenv("TELEGRAM_TOKEN", "t")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "1")

    def cae(*a, **k):
        raise urllib.error.URLError("sin red")

    monkeypatch.setattr(telegram.urllib.request, "urlopen", cae)
    assert telegram.avisar("hola") is False


def test_enviar_explica_el_fallo(monkeypatch):
    monkeypatch.setattr(telegram, "valor_de_entorno", lambda n: None)
    assert "no está configurado" in telegram.enviar("hola")

    monkeypatch.setattr(telegram, "valor_de_entorno", lambda n: "x")

    def error_400(*a, **k):
        raise urllib.error.HTTPError("u", 400, "Bad Request", {}, None)

    monkeypatch.setattr(telegram.urllib.request, "urlopen", error_400)
    assert "400" in telegram.enviar("hola")

    def cae(*a, **k):
        raise urllib.error.URLError("sin red")

    monkeypatch.setattr(telegram.urllib.request, "urlopen", cae)
    assert "conectar" in telegram.enviar("hola")

    bien = lambda *a, **k: Respuesta(b'{"ok": true}')  # noqa: E731
    monkeypatch.setattr(telegram.urllib.request, "urlopen", bien)
    assert telegram.enviar("hola") is None
