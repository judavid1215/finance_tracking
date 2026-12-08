"""Copia de seguridad de la base en Dropbox (API HTTP v2, solo librería estándar).

Pensado para una Raspberry Pi sin pantalla: la autorización usa PKCE (sin clave secreta) y se
hace una sola vez; se abre el enlace en cualquier navegador y se pega el código en la terminal.
Se guarda un *refresh token* que no caduca, y de él salen los tokens de acceso (4 h) cuando hacen
falta. La app de Dropbox debe ser de tipo "App folder": solo ve su carpeta.

Flujo: `copia_consistente` (API de copia de SQLite, válida con la web escribiendo) -> comprobar
integridad -> cifrar (AES-256-GCM, ver `cifrado`) -> subir con nombre y fecha -> podar las más
antiguas. A Dropbox nunca llega la base en claro: sin `FINANZAS_CLAVE` no se sube nada. Al
restaurar se descifra y se comprueba la integridad antes de tocar la base.
"""

import base64
import hashlib
import json
import os
import secrets
import sqlite3
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

from . import cifrado

PREFIJO = "finanzas-"
SUFIJO = ".sqlite3"
SUFIJO_CIFRADO = SUFIJO + ".enc"  # copias nuevas; las antiguas, en claro, se siguen leyendo
CONSERVAR = 30  # copias que se mantienen en Dropbox

_AUTORIZAR = "https://www.dropbox.com/oauth2/authorize"
_TOKEN = "https://api.dropboxapi.com/oauth2/token"
_API = "https://api.dropboxapi.com/2/"
_CONTENIDO = "https://content.dropboxapi.com/2/"


# --- configuración -------------------------------------------------------------------------


def _raiz() -> Path:
    return Path(__file__).resolve().parents[2]


def valor_de_entorno(nombre: str, base: Path | None = None) -> str | None:
    """Valor de `nombre` en el entorno o en el `.env` de la raíz del proyecto (sin librerías).

    Acepta `CLAVE=valor` con espacios alrededor del `=`, comillas y comentarios con `#`.
    """
    if os.environ.get(nombre, "").strip():
        return os.environ[nombre].strip()
    try:
        lineas = ((base or _raiz()) / ".env").read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    for linea in lineas:
        clave, igual, valor = linea.partition("=")
        if igual and clave.strip() == nombre:
            return valor.split(" #")[0].strip().strip("\"'") or None
    return None


def guardar_config(app_key: str, refresh_token: str, base: Path | None = None) -> Path:
    """Escribe las dos variables en `.env` (sustituye las que haya; el resto no se toca).

    Deja el fichero con permisos solo para el usuario en Linux. Devuelve la ruta del `.env`.
    """
    env = (base or _raiz()) / ".env"
    nuevas = {"DROPBOX_APP_KEY": app_key, "DROPBOX_REFRESH_TOKEN": refresh_token}
    try:
        lineas = env.read_text(encoding="utf-8").splitlines()
    except OSError:
        lineas = []
    lineas = [ln for ln in lineas if ln.partition("=")[0].strip() not in nuevas]
    lineas += [f"{k}={v}" for k, v in nuevas.items()]
    env.write_text("\n".join(lineas) + "\n", encoding="utf-8")
    try:
        env.chmod(0o600)
    except OSError:
        pass  # Windows no tiene este modelo de permisos
    return env


def leer_config(base: Path | None = None) -> dict:
    """Credenciales de `.env` o del entorno. ValueError si falta alguna."""
    app_key = valor_de_entorno("DROPBOX_APP_KEY", base)
    token = valor_de_entorno("DROPBOX_REFRESH_TOKEN", base)
    if not (app_key and token):
        raise ValueError(
            "Dropbox no está configurado (faltan DROPBOX_APP_KEY y DROPBOX_REFRESH_TOKEN "
            "en .env): ejecuta `python backup.py autorizar`"
        )
    clave = valor_de_entorno("FINANZAS_CLAVE", base)
    if not clave:
        raise ValueError(
            "Falta FINANZAS_CLAVE en .env: las copias se cifran antes de subirlas "
            "(genera una con `python backup.py clave`)"
        )
    return {"app_key": app_key, "refresh_token": token, "clave": clave}


# --- HTTP ----------------------------------------------------------------------------------


def _abrir(peticion: urllib.request.Request) -> bytes:
    """Hace la petición y devuelve el cuerpo. Los tests sustituyen esta función."""
    try:
        with urllib.request.urlopen(peticion, timeout=60) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        cuerpo = e.read().decode("utf-8", errors="replace")[:300]
        raise OSError(f"Dropbox respondió {e.code}: {cuerpo}") from None
    except urllib.error.URLError as e:
        raise OSError(f"No se pudo conectar con Dropbox: {e.reason}") from None


def _token_nuevo(datos: dict) -> dict:
    cuerpo = urllib.parse.urlencode(datos).encode()
    return json.loads(_abrir(urllib.request.Request(_TOKEN, data=cuerpo)))


def token_acceso(cfg: dict) -> str:
    resp = _token_nuevo(
        {
            "grant_type": "refresh_token",
            "refresh_token": cfg["refresh_token"],
            "client_id": cfg["app_key"],
        }
    )
    return resp["access_token"]


def _rpc(token: str, metodo: str, cuerpo: dict) -> dict:
    peticion = urllib.request.Request(
        _API + metodo,
        data=json.dumps(cuerpo).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    return json.loads(_abrir(peticion) or b"{}")


def _contenido(token: str, metodo: str, arg: dict, datos: bytes | None = None) -> bytes:
    cabeceras = {"Authorization": f"Bearer {token}", "Dropbox-API-Arg": json.dumps(arg)}
    if datos is not None:
        cabeceras["Content-Type"] = "application/octet-stream"
    return _abrir(urllib.request.Request(_CONTENIDO + metodo, data=datos, headers=cabeceras))


# --- autorización (una vez) ----------------------------------------------------------------


def iniciar_autorizacion(app_key: str) -> tuple[str, str]:
    """Devuelve (url para abrir en el navegador, verificador PKCE que hay que conservar)."""
    verificador = secrets.token_urlsafe(64)
    desafio = (
        base64.urlsafe_b64encode(hashlib.sha256(verificador.encode()).digest())
        .rstrip(b"=")
        .decode()
    )
    consulta = urllib.parse.urlencode(
        {
            "client_id": app_key,
            "response_type": "code",
            "token_access_type": "offline",  # da refresh token
            "code_challenge": desafio,
            "code_challenge_method": "S256",
        }
    )
    return f"{_AUTORIZAR}?{consulta}", verificador


def canjear_codigo(app_key: str, codigo: str, verificador: str) -> str:
    """Cambia el código que muestra Dropbox por el refresh token."""
    resp = _token_nuevo(
        {
            "grant_type": "authorization_code",
            "code": codigo.strip(),
            "client_id": app_key,
            "code_verifier": verificador,
        }
    )
    if "refresh_token" not in resp:
        raise ValueError("Dropbox no devolvió refresh token (¿falta token_access_type=offline?)")
    return resp["refresh_token"]


# --- copia y restauración ------------------------------------------------------------------


def copia_consistente(ruta_db: Path, destino: Path) -> None:
    """Copia la base a `destino` con la API de copia de SQLite y comprueba su integridad.

    A diferencia de copiar el fichero, es correcta aunque haya otra conexión escribiendo y no
    depende de los ficheros -wal/-shm. Lanza ValueError si la copia no pasa la comprobación.
    """
    if not Path(ruta_db).exists():
        raise FileNotFoundError(f"No existe la base {ruta_db}")
    origen = sqlite3.connect(f"file:{Path(ruta_db).as_posix()}?mode=ro", uri=True)
    copia = sqlite3.connect(destino)
    try:
        origen.backup(copia)
        _comprobar(copia)
    finally:
        copia.close()
        origen.close()


def _comprobar(conn: sqlite3.Connection) -> None:
    resultado = conn.execute("PRAGMA integrity_check").fetchone()[0]
    if resultado != "ok":
        raise ValueError(f"La base no pasa la comprobación de integridad: {resultado}")


# Solo estas tablas deciden si hay algo nuevo que respaldar: una compra o venta nueva, editada o
# borrada, o un cambio de usuario o contraseña (para que una restauración no devuelva la anterior).
# Cualquier otro cambio (precios, grupos, préstamos...) no dispara una copia por sí solo.
TABLAS_CON_HUELLA = ("compras", "ventas", "usuarios")


def huella(conn: sqlite3.Connection) -> str:
    """Resumen (sha256) de tus compras y ventas."""
    h = hashlib.sha256()
    existentes = {f[0] for f in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for nombre in TABLAS_CON_HUELLA:
        if nombre not in existentes:
            continue
        h.update(nombre.encode())
        for fila in conn.execute(f'SELECT * FROM "{nombre}" ORDER BY id'):
            h.update(repr(tuple(fila)).encode())
    return h.hexdigest()


def _ruta_huella(ruta_db: Path) -> Path:
    return Path(ruta_db).with_name(Path(ruta_db).name + ".huella")


def nombre_copia(ahora: datetime | None = None) -> str:
    ahora = ahora or datetime.now(UTC)
    return f"{PREFIJO}{ahora:%Y%m%d-%H%M%S}{SUFIJO_CIFRADO}"  # en UTC; ordena igual por nombre


def _es_copia(nombre: str) -> bool:
    return nombre.startswith(PREFIJO) and nombre.endswith((SUFIJO, SUFIJO_CIFRADO))


def listar(cfg: dict, token: str | None = None) -> list[dict]:
    """Copias en Dropbox, de la más reciente a la más antigua: [{nombre, tamano}]."""
    token = token or token_acceso(cfg)
    resp = _rpc(token, "files/list_folder", {"path": ""})
    entradas = resp["entries"]
    while resp.get("has_more"):
        resp = _rpc(token, "files/list_folder/continue", {"cursor": resp["cursor"]})
        entradas += resp["entries"]
    copias = [
        {"nombre": e["name"], "tamano": e.get("size", 0)}
        for e in entradas
        if e.get(".tag") == "file" and _es_copia(e["name"])
    ]
    return sorted(copias, key=lambda c: c["nombre"], reverse=True)


def subir(
    ruta_db: Path,
    cfg: dict,
    conservar: int = CONSERVAR,
    ahora: datetime | None = None,
    forzar: bool = False,
) -> dict:
    """Hace una copia consistente, la sube y poda. Devuelve {nombre, tamano, borradas, omitida}.

    Si tus datos no han cambiado desde la última copia subida (ver `huella`), no sube nada y
    devuelve `omitida=True`, salvo con `forzar`. La huella de la última subida se guarda al lado
    de la base (`<base>.huella`).
    """
    if conservar < 1:
        raise ValueError("conservar: debe ser al menos 1")
    guardada = _ruta_huella(ruta_db)
    if not forzar and Path(ruta_db).exists():
        # Comprobación barata (solo lectura, sin copiar ni cifrar): permite llamar a `subir` cada
        # pocos minutos sin coste. La huella definitiva se vuelve a calcular sobre la copia.
        origen = sqlite3.connect(f"file:{Path(ruta_db).as_posix()}?mode=ro", uri=True)
        try:
            actual = huella(origen)
        finally:
            origen.close()
        try:
            if guardada.read_text().strip() == actual:
                return {"nombre": None, "tamano": 0, "borradas": [], "omitida": True}
        except OSError:
            pass
    with tempfile.TemporaryDirectory() as tmp:
        temporal = Path(tmp) / "copia.sqlite3"
        copia_consistente(ruta_db, temporal)
        conn = sqlite3.connect(temporal)
        try:
            nueva = huella(conn)
        finally:
            conn.close()
        datos = cifrado.cifrar(temporal.read_bytes(), cfg["clave"])
    if not forzar:
        try:
            if guardada.read_text().strip() == nueva:
                return {"nombre": None, "tamano": 0, "borradas": [], "omitida": True}
        except OSError:
            pass
    nombre = nombre_copia(ahora)
    token = token_acceso(cfg)
    _contenido(token, "files/upload", {"path": f"/{nombre}", "mode": "add", "mute": True}, datos)
    guardada.write_text(nueva)  # solo tras subir bien: si falla, la próxima vez se reintenta
    sobran = listar(cfg, token)[conservar:]
    for c in sobran:
        _rpc(token, "files/delete_v2", {"path": f"/{c['nombre']}"})
    return {
        "nombre": nombre,
        "tamano": len(datos),
        "borradas": [c["nombre"] for c in sobran],
        "omitida": False,
    }


def base_vacia(ruta_db: Path) -> bool:
    """True si la base no existe o no tiene instrumentos, compras ni ventas.

    Una base que no se puede abrir como SQLite (estropeada) NO se considera vacía: no se
    sustituye sola.
    """
    if not Path(ruta_db).exists():
        return True
    try:
        conn = sqlite3.connect(f"file:{Path(ruta_db).as_posix()}?mode=ro", uri=True)
        try:
            existentes = {
                f[0] for f in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
            }
            for tabla in ("instrumentos", "compras", "ventas"):
                if (
                    tabla in existentes
                    and conn.execute(f"SELECT 1 FROM {tabla} LIMIT 1").fetchone()
                ):
                    return False
            return True
        finally:
            conn.close()
    except sqlite3.DatabaseError:
        return False


def recuperar_si_vacia(ruta_db: Path, cfg: dict) -> dict | None:
    """Si la base falta o está vacía, restaura la copia más reciente de Dropbox.

    Devuelve el resultado de `restaurar`, o None si la base tiene datos y no se toca nada.
    Lanza ValueError si no hay copias y OSError si falla Dropbox.
    """
    if not base_vacia(ruta_db):
        return None
    return restaurar(ruta_db, cfg)


def restaurar(ruta_db: Path, cfg: dict, nombre: str | None = None) -> dict:
    """Descarga una copia (la más reciente si no se indica) y sustituye la base.

    Antes de tocar nada comprueba que lo descargado es una base SQLite íntegra. La base actual
    se conserva al lado como `<base>.antes-de-restaurar`. Con la web parada: si no, seguiría
    teniendo abierto el fichero antiguo.
    """
    token = token_acceso(cfg)
    if nombre is None:
        copias = listar(cfg, token)
        if not copias:
            raise ValueError("No hay copias en Dropbox")
        nombre = copias[0]["nombre"]
    elif "/" in nombre or not _es_copia(nombre):
        raise ValueError(f"Nombre de copia no válido: {nombre}")
    datos = _contenido(token, "files/download", {"path": f"/{nombre}"})
    if cifrado.esta_cifrado(datos):
        datos = cifrado.descifrar(datos, cfg["clave"])  # ClaveIncorrecta (ValueError) si no vale
    ruta_db = Path(ruta_db)
    ruta_db.parent.mkdir(parents=True, exist_ok=True)
    nueva = ruta_db.with_name(ruta_db.name + ".descarga")
    nueva.write_bytes(datos)
    try:
        conn = sqlite3.connect(nueva)
        try:
            _comprobar(conn)
            conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
        finally:
            conn.close()
    except Exception:
        nueva.unlink(missing_ok=True)
        raise
    anterior = None
    if ruta_db.exists():
        anterior = ruta_db.with_name(ruta_db.name + ".antes-de-restaurar")
        os.replace(ruta_db, anterior)
    for extra in ("-wal", "-shm"):  # restos de la base anterior no valen para la nueva
        ruta_db.with_name(ruta_db.name + extra).unlink(missing_ok=True)
    os.replace(nueva, ruta_db)
    _ruta_huella(ruta_db).unlink(missing_ok=True)  # la próxima copia se sube siempre
    return {"nombre": nombre, "anterior": str(anterior) if anterior else None}
