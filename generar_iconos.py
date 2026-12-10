"""Genera los iconos de la PWA (sin dependencias): python generar_iconos.py

Fondo oscuro con una línea ascendente. Escribe PNG en src/finanzas/web/static/iconos/.
Solo hace falta volver a ejecutarlo si se quiere cambiar el dibujo.
"""

import struct
import zlib
from pathlib import Path

DESTINO = Path(__file__).parent / "src" / "finanzas" / "web" / "static" / "iconos"
FONDO = (15, 18, 22)
LINEA = (79, 140, 255)
PUNTO = (34, 197, 94)
# Puntos de la línea en coordenadas 0..1 (x, y con y hacia abajo)
RUTA = [(0.20, 0.68), (0.38, 0.50), (0.52, 0.60), (0.80, 0.30)]


def _distancia(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return ((px - ax - t * dx) ** 2 + (py - ay - t * dy) ** 2) ** 0.5


def dibujar(tam: int, margen: float = 0.0) -> bytes:
    """`margen`: fracción del lado que se deja libre alrededor (icono «maskable»)."""
    esc = 1 - 2 * margen
    pts = [(margen + x * esc, margen + y * esc) for x, y in RUTA]
    grosor = 0.045 * esc
    sub = 3  # supermuestreo para suavizar los bordes
    filas = []
    for j in range(tam):
        fila = bytearray([0])
        for i in range(tam):
            acum = [0, 0, 0]
            for sj in range(sub):
                for si in range(sub):
                    x = (i + (si + 0.5) / sub) / tam
                    y = (j + (sj + 0.5) / sub) / tam
                    color = FONDO
                    if ((x - pts[-1][0]) ** 2 + (y - pts[-1][1]) ** 2) ** 0.5 < grosor * 1.7:
                        color = PUNTO
                    elif any(
                        _distancia(x, y, *pts[k], *pts[k + 1]) < grosor for k in range(len(pts) - 1)
                    ):
                        color = LINEA
                    for c in range(3):
                        acum[c] += color[c]
            fila += bytes(round(a / (sub * sub)) for a in acum)
        filas.append(bytes(fila))
    crudo = b"".join(filas)

    def trozo(tipo: bytes, datos: bytes) -> bytes:
        cuerpo = tipo + datos
        return struct.pack(">I", len(datos)) + cuerpo + struct.pack(">I", zlib.crc32(cuerpo))

    cabecera = struct.pack(">IIBBBBB", tam, tam, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + trozo(b"IHDR", cabecera)
        + trozo(b"IDAT", zlib.compress(crudo, 9))
        + trozo(b"IEND", b"")
    )


if __name__ == "__main__":
    DESTINO.mkdir(parents=True, exist_ok=True)
    # Fondo a sangre (sin esquinas): iOS y Android aplican su propia máscara redondeada.
    for nombre, tam, margen in (
        ("icono-192.png", 192, 0.0),
        ("icono-512.png", 512, 0.0),
        ("icono-maskable-512.png", 512, 0.10),
        ("apple-touch-icon.png", 180, 0.0),
    ):
        (DESTINO / nombre).write_bytes(dibujar(tam, margen))
        print("escrito", nombre)
