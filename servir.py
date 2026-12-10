"""Arranca la web para verla desde el móvil. Uso: python servir.py [puerto]

Escucha en toda la red local (0.0.0.0): abre http://<ip-de-la-raspberry>:8001 desde el móvil.
La web solo lee la base de datos; los precios se actualizan desde aquí: al arrancar y después
cada INTERVALO segundos mientras el servidor esté activo (histórico que falte + precio de ahora). También se actualiza justo después de importar un CSV.
"""

import os
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))  # para poder importar "finanzas"

from finanzas import acceso, actualizacion, backup, backup_ca, db  # noqa: E402
from finanzas.web.app import crear_app  # noqa: E402

# FINANZAS_DB permite arrancar con otra base (ej. una de prueba) sin tocar la tuya.
RUTA_DB = Path(os.environ.get("FINANZAS_DB") or Path(__file__).parent / "data" / "finanzas.sqlite3")
INTERVALO = 30  # segundos entre actualizaciones
INTERVALO_COPIA = 120  # segundos entre comprobaciones de "¿hay datos nuevos que respaldar?"
bloqueo = threading.Lock()  # una sola actualización a la vez (bucle e importación de CSV)
bloqueo_copia = threading.Lock()  # una sola copia a Dropbox a la vez
ultima = {"hora": None}  # cuándo terminó la última actualización (ISO UTC); la lee la web


def _errores(res: dict) -> list[str]:
    """Los fallos de una actualización, en texto (Yahoo puede fallar sin que sea grave)."""
    malos = [
        f"{f['nombre']}: {f['mensaje']}"
        for f in res["historicos"] + res["ahora"]["filas"] + res["horas"] + res["ticks"]
        if f["estado"] == "error"
    ]
    malos += [
        f"{f['divisa']}/EUR: {f['mensaje']}"
        for f in res["divisas"] + res["ahora"]["divisas"]
        if f["estado"] == "error"
    ]
    return malos


def actualizar() -> None:
    """Una actualización completa con su propia conexión (SQLite no comparte conexiones entre
    hilos). Nunca lanza: si falla, lo cuenta y la web sigue con lo que ya hay."""
    try:
        with bloqueo:
            conn = db.conectar(RUTA_DB)
            try:
                res = actualizacion.refrescar(conn)
            finally:
                conn.close()
    except Exception as e:  # noqa: BLE001 - el hilo no debe morir por un fallo de red o de base
        print(f"[actualización] fallo: {e}")
        return
    ultima["hora"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    errores = _errores(res)
    print("[actualización] hecha" + (f" con {len(errores)} errores:" if errores else ""))
    for e in dict.fromkeys(errores):
        print(f"  {e}")


def copiar(silencioso: bool = False) -> None:
    """Sube una copia a Dropbox si tus datos han cambiado. Nunca lanza ni bloquea la web: si
    Dropbox no está configurado o falla la red, lo cuenta y sigue. `silencioso`: no escribe nada
    cuando no hay cambios ni configuración (para la comprobación periódica)."""
    try:
        cfg = backup.leer_config()
    except ValueError:
        if not silencioso:
            print("[backup] Dropbox no configurado: no se hace copia (python backup.py autorizar)")
        return
    try:
        with bloqueo_copia:
            res = backup.subir(RUTA_DB, cfg)
    except Exception as e:  # noqa: BLE001 - un fallo de copia no debe afectar a la importación
        print(f"[backup] fallo: {e}")
        return
    if res["omitida"]:
        if not silencioso:
            print("[backup] sin cambios")
    else:
        print(f"[backup] subida {res['nombre']}")
    copiar_ca(cfg)


def copiar_ca(cfg: dict) -> None:
    """Sube la CA de Caddy (cifrada) si cambió. Solo si hay carpeta (FINANZAS_CA_DIR). Nunca
    lanza: un fallo aquí no debe afectar a la copia de la base."""
    carpeta = os.environ.get("FINANZAS_CA_DIR")
    if not carpeta or not Path(carpeta).is_dir():
        return
    try:
        with bloqueo_copia:
            res = backup_ca.subir(Path(carpeta), RUTA_DB.with_name("caddy-ca.huella"), cfg)
    except Exception as e:  # noqa: BLE001
        print(f"[backup] CA de Caddy: fallo: {e}")
        return
    if not res["omitida"]:
        print(f"[backup] subida {backup_ca.NOMBRE}")


def _bucle_copia(parar: threading.Event) -> None:
    """Cada INTERVALO_COPIA segundos mira si tus datos han cambiado y, solo entonces, sube."""
    while not parar.wait(INTERVALO_COPIA):
        copiar(silencioso=True)


def recuperar() -> None:
    """Al arrancar: si la base falta o está vacía, la recupera de Dropbox. Nunca toca una base
    con datos, ni una distinta de la habitual (FINANZAS_DB, p. ej. una de prueba). Si no puede,
    sigue con una base vacía como siempre y lo vuelve a intentar en el siguiente arranque."""
    if os.environ.get("FINANZAS_DB") or not backup.base_vacia(RUTA_DB):
        return
    try:
        cfg = backup.leer_config()
    except ValueError:
        print("[backup] La base está vacía y Dropbox no está configurado: no se recupera nada")
        return
    print("[backup] La base falta o está vacía: recuperando la última copia de Dropbox...")
    try:
        res = backup.recuperar_si_vacia(RUTA_DB, cfg)
    except Exception as e:  # noqa: BLE001 - se arranca igualmente, con la base vacía
        print(f"[backup] no se pudo recuperar: {e}")
        return
    print(f"[backup] recuperada {res['nombre']}")


def copia_manual() -> dict:
    """Copia a Dropbox al momento (botón de la web), aunque no haya cambios. A diferencia de
    `copiar`, deja que suba el error al botón. Lanza ValueError si Dropbox no está configurado."""
    cfg = backup.leer_config()
    with bloqueo_copia:
        return backup.subir(RUTA_DB, cfg, forzar=True)


def tras_importar() -> None:
    """Después de importar un CSV: copia en segundo plano (no retrasa la respuesta) y actualiza."""
    threading.Thread(target=copiar, daemon=True).start()
    actualizar()


def tras_operacion() -> None:
    """Después de crear, editar o borrar una compra o venta: copia en segundo plano."""
    threading.Thread(target=copiar, daemon=True).start()


def _bucle(parar: threading.Event) -> None:
    """Una actualización cada INTERVALO segundos contados desde que empieza la anterior (si una
    dura más que el intervalo, la siguiente empieza nada más acabar)."""
    proximo = time.monotonic() + INTERVALO
    while not parar.wait(max(0, proximo - time.monotonic())):
        proximo = time.monotonic() + INTERVALO
        actualizar()


if __name__ == "__main__":
    puerto = int(sys.argv[1]) if len(sys.argv) > 1 else 8001
    recuperar()
    print("Actualizando precios antes de arrancar (puede tardar)...")
    actualizar()
    threading.Thread(target=_bucle, args=(threading.Event(),), daemon=True).start()
    if not os.environ.get("FINANZAS_DB"):  # con una base de prueba no se respalda nada
        threading.Thread(target=_bucle_copia, args=(threading.Event(),), daemon=True).start()
    conn = db.conectar(RUTA_DB)
    try:
        if not acceso.hay_usuarios(conn):
            print("[acceso] No hay ningún usuario: nadie podrá entrar (python crear_usuario.py)")
    finally:
        conn.close()
    crear_app(
        RUTA_DB,
        secreto=acceso.cargar_secreto(RUTA_DB.with_name("secreto.key")),
        actualizado=lambda: ultima["hora"],
        tras_importar=tras_importar,
        tras_operacion=tras_operacion,
        # con una base de prueba (FINANZAS_DB) nada se respalda, tampoco a mano
        copia_ahora=None if os.environ.get("FINANZAS_DB") else copia_manual,
        # FINANZAS_PROXY=1 solo cuando Caddy es la única entrada (ver docker-compose.yml)
        detras_de_proxy=os.environ.get("FINANZAS_PROXY") == "1",
    ).run(
        host="0.0.0.0", port=puerto
    )
