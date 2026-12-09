"""Avisos por Telegram (solo salientes: no abre ningún puerto).

Se configura con `TELEGRAM_TOKEN` y `TELEGRAM_CHAT_ID` (entorno o `.env`). Los mensajes
solo van a ese `chat_id`. Sin configurar, `avisar` no hace nada; un fallo al enviar nunca
rompe quien avisa (un backup correcto no debe fallar porque Telegram esté caído).
"""

import json
import urllib.error
import urllib.request

from .backup import valor_de_entorno

_API = "https://api.telegram.org/bot{token}/sendMessage"


def configuracion() -> tuple[str, str] | None:
    token = valor_de_entorno("TELEGRAM_TOKEN")
    chat = valor_de_entorno("TELEGRAM_CHAT_ID")
    return (token, chat) if token and chat else None


def avisar(texto: str) -> bool:
    """Envía `texto` al chat configurado. Devuelve True si Telegram lo aceptó."""
    cfg = configuracion()
    if cfg is None:
        return False
    token, chat = cfg
    cuerpo = json.dumps({"chat_id": chat, "text": texto}).encode()
    peticion = urllib.request.Request(
        _API.format(token=token), data=cuerpo, headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(peticion, timeout=15) as r:
            return bool(json.loads(r.read()).get("ok"))
    except (OSError, ValueError, urllib.error.URLError):
        return False
