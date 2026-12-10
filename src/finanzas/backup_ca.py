"""Copia cifrada de la CA de Caddy en Dropbox.

La CA (certificado raíz + clave) es lo que hace que el móvil se fíe de la web. Si se pierde, Caddy
crea otra y hay que reinstalarla en cada dispositivo. Aquí se empaqueta esa carpeta (solo los
ficheros sueltos: raíz e intermedio con sus claves), se cifra igual que la base (AES-256-GCM,
`FINANZAS_CLAVE`) y se sube como `caddy-ca.tar.enc`, un único fichero que se sobrescribe (Dropbox
guarda el historial de versiones). El nombre no empieza por `finanzas-`, así que ni el listado ni
la poda de las copias de la base lo tocan. Solo se sube si el contenido cambia, es decir, casi nunca.
"""

import hashlib
import io
import tarfile
from pathlib import Path

from . import backup, cifrado

NOMBRE = "caddy-ca.tar.enc"
_MAX_FICHERO = 1_000_000  # son certificados y claves de unos KB: algo más grande no es la CA


def empaquetar(carpeta: Path) -> bytes:
    """Tar determinista (mismo contenido -> mismos bytes) con los ficheros sueltos de la carpeta."""
    ficheros = sorted(p for p in Path(carpeta).iterdir() if p.is_file() and not p.is_symlink())
    if not ficheros:
        raise ValueError(f"No hay ficheros de la CA en {carpeta}")
    salida = io.BytesIO()
    with tarfile.open(fileobj=salida, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        for ruta in ficheros:
            datos = ruta.read_bytes()
            info = tarfile.TarInfo(ruta.name)
            info.size, info.mode, info.mtime = len(datos), 0o600, 0
            tar.addfile(info, io.BytesIO(datos))
    return salida.getvalue()


def desempaquetar(datos: bytes) -> dict[str, bytes]:
    """Ficheros {nombre: contenido} de un tar de `empaquetar`. Rechaza rutas raras o enlaces."""
    ficheros = {}
    with tarfile.open(fileobj=io.BytesIO(datos), mode="r") as tar:
        for miembro in tar.getmembers():
            nombre = miembro.name
            if (
                not miembro.isfile()
                or nombre in ("", ".", "..")
                or "/" in nombre
                or "\\" in nombre
                or miembro.size > _MAX_FICHERO
            ):
                raise ValueError(f"Contenido no válido en la copia de la CA: {nombre!r}")
            ficheros[nombre] = tar.extractfile(miembro).read()
    if not ficheros:
        raise ValueError("La copia de la CA está vacía")
    return ficheros


def subir(carpeta: Path, ruta_huella: Path, cfg: dict, forzar: bool = False) -> dict:
    """Sube la CA si ha cambiado desde la última subida. Devuelve {tamano, omitida}.

    `ruta_huella`: dónde se recuerda lo ya subido (fuera de `carpeta`, que va montada en solo
    lectura). Solo se escribe tras subir bien: si falla, la próxima vez se reintenta.
    """
    paquete = empaquetar(carpeta)
    huella = hashlib.sha256(paquete).hexdigest()
    if not forzar:
        try:
            if Path(ruta_huella).read_text().strip() == huella:
                return {"tamano": 0, "omitida": True}
        except OSError:
            pass
    datos = cifrado.cifrar(paquete, cfg["clave"])
    token = backup.token_acceso(cfg)
    backup._contenido(
        token, "files/upload", {"path": f"/{NOMBRE}", "mode": "overwrite", "mute": True}, datos
    )
    Path(ruta_huella).write_text(huella)
    return {"tamano": len(datos), "omitida": False}


def restaurar(destino: Path, cfg: dict, forzar: bool = False) -> list[str]:
    """Baja la CA de Dropbox y la escribe en `destino`. Devuelve los nombres restaurados.

    Para una Pi nueva o tras perder `caddy_data`, con Caddy parado. Si `destino` ya tiene
    ficheros, se niega (no pisar una CA que sí funciona) salvo con `forzar`.
    """
    destino = Path(destino)
    if destino.exists() and any(destino.iterdir()) and not forzar:
        raise ValueError(f"{destino} ya tiene ficheros: no se pisa (usa --forzar si es lo que quieres)")
    datos = backup._contenido(backup.token_acceso(cfg), "files/download", {"path": f"/{NOMBRE}"})
    ficheros = desempaquetar(cifrado.descifrar(datos, cfg["clave"]))
    destino.mkdir(parents=True, exist_ok=True)
    for nombre, contenido in ficheros.items():
        ruta = destino / nombre
        ruta.write_bytes(contenido)
        try:
            ruta.chmod(0o600)
        except OSError:
            pass  # Windows
    return sorted(ficheros)
