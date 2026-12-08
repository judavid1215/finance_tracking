"""Acceso a la web: usuarios con contraseña (hash scrypt con sal), secreto para firmar las
cookies de sesión y límite de intentos fallidos.

La contraseña nunca se guarda: solo `scrypt$N$r$p$sal$hash` (base64). La sesión es una cookie
firmada de Flask; lleva una huella del hash, así que cambiar la contraseña cierra todas las
sesiones abiertas.
"""

import base64
import hashlib
import hmac
import math
import os
import secrets
import sqlite3
import time
from pathlib import Path

_N, _R, _P = 2**15, 8, 1  # coste de scrypt (~100 ms; aguanta bien en una Raspberry Pi)
_SAL, _LARGO = 16, 32
_MAXMEM = 128 * _N * _R * 2  # margen sobre los 32 MiB que necesita scrypt
MIN_PASSWORD = 12


def _b64(datos: bytes) -> str:
    return base64.b64encode(datos).decode()


def hashear(password: str) -> str:
    """Hash scrypt con sal aleatoria, listo para guardar."""
    if len(password) < MIN_PASSWORD:
        raise ValueError(f"La contraseña debe tener al menos {MIN_PASSWORD} caracteres")
    sal = os.urandom(_SAL)
    h = hashlib.scrypt(
        password.encode(), salt=sal, n=_N, r=_R, p=_P, dklen=_LARGO, maxmem=_MAXMEM
    )
    return f"scrypt${_N}${_R}${_P}${_b64(sal)}${_b64(h)}"


def verificar(password: str, guardado: str) -> bool:
    """¿Coincide la contraseña con el hash guardado? Comparación en tiempo constante."""
    try:
        esquema, n, r, p, sal, esperado = guardado.split("$")
        if esquema != "scrypt":
            return False
        esperado_b = base64.b64decode(esperado)
        h = hashlib.scrypt(
            password.encode(),
            salt=base64.b64decode(sal),
            n=int(n),
            r=int(r),
            p=int(p),
            dklen=len(esperado_b),
            maxmem=128 * int(n) * int(r) * 2,
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(h, esperado_b)


# Hash de relleno: se verifica contra él cuando el usuario no existe, para que acertar el
# nombre de usuario no se note en el tiempo de respuesta.
_RELLENO = hashear("relleno-sin-uso-0000")


def huella(hash_guardado: str) -> str:
    """Identifica la contraseña actual sin revelarla; va dentro de la sesión."""
    return hashlib.sha256(hash_guardado.encode()).hexdigest()[:16]


def guardar_usuario(conn: sqlite3.Connection, usuario: str, password: str) -> bool:
    """Crea el usuario o, si ya existe, le cambia la contraseña (lo que cierra sus sesiones).
    Devuelve True si lo ha creado."""
    usuario = usuario.strip()
    if not usuario:
        raise ValueError("El usuario no puede estar vacío")
    nuevo = hashear(password)
    with conn:
        cur = conn.execute("UPDATE usuarios SET hash = ? WHERE usuario = ?", (nuevo, usuario))
        if cur.rowcount:
            return False
        conn.execute("INSERT INTO usuarios (usuario, hash) VALUES (?, ?)", (usuario, nuevo))
        return True


def hay_usuarios(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT 1 FROM usuarios LIMIT 1").fetchone() is not None


def autenticar(conn: sqlite3.Connection, usuario: str, password: str) -> sqlite3.Row | None:
    """La fila del usuario si la contraseña es correcta; None si no (o si no existe)."""
    fila = conn.execute(
        "SELECT usuario, hash FROM usuarios WHERE usuario = ?", (usuario.strip(),)
    ).fetchone()
    ok = verificar(password, fila["hash"] if fila else _RELLENO)
    return fila if (fila and ok) else None


def sesion_valida(conn: sqlite3.Connection, usuario, v) -> bool:
    """¿Sigue siendo válida una sesión? El usuario existe y no ha cambiado su contraseña."""
    if not usuario or not v:
        return False
    fila = conn.execute("SELECT hash FROM usuarios WHERE usuario = ?", (usuario,)).fetchone()
    return fila is not None and hmac.compare_digest(huella(fila["hash"]), str(v))


def cargar_secreto(ruta: str | Path) -> str:
    """Secreto para firmar las cookies. Viene de FINANZAS_SECRETO o, si no, de un fichero que se
    crea la primera vez (fuera del repositorio: data/ está en .gitignore)."""
    desde_entorno = os.environ.get("FINANZAS_SECRETO")
    if desde_entorno:
        return desde_entorno
    ruta = Path(ruta)
    if not ruta.exists():
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(secrets.token_hex(32))
        try:
            ruta.chmod(0o600)
        except OSError:
            pass  # Windows: los permisos POSIX no aplican
    return ruta.read_text().strip()


class LimiteIntentos:
    """Bloquea una clave (la IP) tras `maximo` fallos seguidos dentro de `ventana` segundos."""

    def __init__(self, maximo: int = 5, ventana: float = 300, reloj=time.monotonic):
        self.maximo, self.ventana, self.reloj = maximo, ventana, reloj
        self._fallos: dict[str, list[float]] = {}

    def _vigentes(self, clave: str) -> list[float]:
        ahora = self.reloj()
        lista = [t for t in self._fallos.get(clave, []) if ahora - t < self.ventana]
        self._fallos[clave] = lista
        return lista

    def bloqueado(self, clave: str) -> bool:
        return len(self._vigentes(clave)) >= self.maximo

    def fallo(self, clave: str) -> None:
        self._vigentes(clave).append(self.reloj())

    def restantes(self, clave: str) -> int:
        """Fallos que aún se pueden cometer antes del bloqueo."""
        return max(0, self.maximo - len(self._vigentes(clave)))

    def espera(self, clave: str) -> int:
        """Segundos que faltan para poder reintentar (0 si no está bloqueado)."""
        vigentes = self._vigentes(clave)
        if len(vigentes) < self.maximo:
            return 0
        libre = vigentes[-self.maximo] + self.ventana  # cuando caduca el fallo que bloquea
        return max(0, math.ceil(libre - self.reloj()))

    def estado(self, clave: str) -> dict:
        return {
            "maximo": self.maximo,
            "restantes": self.restantes(clave),
            "espera": self.espera(clave),
        }

    def acierto(self, clave: str) -> None:
        self._fallos.pop(clave, None)
