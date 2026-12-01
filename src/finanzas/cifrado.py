"""Cifrado de ficheros con contraseña (AES-256-GCM, clave derivada con scrypt).

Formato: MAGIA (8) | sal (16) | nonce (12) | texto cifrado + etiqueta GCM. La cabecera va
autenticada: cualquier alteración, o una clave equivocada, hace fallar el descifrado.
La clave (frase de paso) vive fuera del repositorio: variable FINANZAS_CLAVE / `.env`.
"""

import os
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

MAGIA = b"FINCIF01"
_SAL, _NONCE = 16, 12
_N, _R, _P = 2**15, 8, 1  # coste de scrypt (~100 ms; aguanta bien en una Raspberry Pi)
MIN_CLAVE = 12


class ClaveIncorrecta(ValueError):
    """La clave no abre el fichero, o éste está dañado o manipulado."""


def _clave(frase: str, sal: bytes) -> bytes:
    return Scrypt(salt=sal, length=32, n=_N, r=_R, p=_P).derive(frase.encode())


def _validar_frase(frase: str) -> None:
    if len(frase or "") < MIN_CLAVE:
        raise ValueError(f"La clave de cifrado debe tener al menos {MIN_CLAVE} caracteres")


def esta_cifrado(datos: bytes) -> bool:
    return datos.startswith(MAGIA)


def cifrar(datos: bytes, frase: str) -> bytes:
    _validar_frase(frase)
    sal, nonce = os.urandom(_SAL), os.urandom(_NONCE)
    cabecera = MAGIA + sal + nonce
    return cabecera + AESGCM(_clave(frase, sal)).encrypt(nonce, datos, cabecera)


def descifrar(datos: bytes, frase: str) -> bytes:
    if not esta_cifrado(datos) or len(datos) < len(MAGIA) + _SAL + _NONCE + 16:
        raise ValueError("No es un fichero cifrado por finanzas")
    _validar_frase(frase)
    corte = len(MAGIA) + _SAL + _NONCE
    cabecera, cuerpo = datos[:corte], datos[corte:]
    sal, nonce = cabecera[len(MAGIA) : len(MAGIA) + _SAL], cabecera[len(MAGIA) + _SAL :]
    try:
        return AESGCM(_clave(frase, sal)).decrypt(nonce, cuerpo, cabecera)
    except InvalidTag:
        raise ClaveIncorrecta("Clave incorrecta o fichero dañado") from None


def cifrar_fichero(origen: Path, destino: Path, frase: str) -> None:
    destino.write_bytes(cifrar(Path(origen).read_bytes(), frase))


def descifrar_fichero(origen: Path, destino: Path, frase: str) -> None:
    destino.write_bytes(descifrar(Path(origen).read_bytes(), frase))
