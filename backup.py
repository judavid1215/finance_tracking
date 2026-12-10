"""Copia de seguridad en Dropbox. Uso:

    python backup.py autorizar        (una vez: enlaza la app de Dropbox)
    python backup.py subir            (copia la base a Dropbox y poda las antiguas;
                                      no sube nada si tus datos no han cambiado)
    python backup.py clave            (genera la clave de cifrado para poner en .env)
    python backup.py descifrar <copia.enc> [salida]   (abre una copia cifrada para leerla)
    python backup.py listar           (copias que hay en Dropbox)
    python backup.py restaurar [nombre]   (con la web parada; por defecto la más reciente)
    python backup.py restaurar-ca <carpeta>   (recupera la CA de Caddy, con Caddy parado)

`subir` también sube la CA de Caddy (cifrada) si FINANZAS_CA_DIR apunta a su carpeta.

Sale con código distinto de 0 si algo falla, para que systemd/cron lo registren.
"""

import argparse
import os
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))  # para poder importar "finanzas"

from finanzas import backup, backup_ca, cifrado, telegram  # noqa: E402

RUTA_DB = Path(os.environ.get("FINANZAS_DB") or Path(__file__).parent / "data" / "finanzas.sqlite3")


def autorizar() -> None:
    print("1. En https://www.dropbox.com/developers/apps crea una app:")
    print("   Scoped access -> App folder -> nombre libre.")
    print("2. En su pestaña Permissions marca files.content.write y files.content.read")
    print("   (y list: files.metadata.read) y pulsa Submit.")
    print("3. Copia el 'App key' de la pestaña Settings (puede ir en .env: DROPBOX_APP_KEY=...).\n")
    app_key = backup.valor_de_entorno("DROPBOX_APP_KEY")
    if app_key:
        print("App key leída de DROPBOX_APP_KEY.")
    else:
        app_key = input("App key: ").strip()
    url, verificador = backup.iniciar_autorizacion(app_key)
    print(f"\nAbre este enlace en cualquier navegador, acepta y copia el código:\n\n{url}\n")
    codigo = input("Código: ").strip()
    token = backup.canjear_codigo(app_key, codigo, verificador)
    ruta = backup.guardar_config(app_key, token)
    print(f"Listo. Credenciales guardadas en {ruta} (no lo subas a git).")


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description="Copia de seguridad en Dropbox")
    sub = p.add_subparsers(dest="orden", required=True)
    sub.add_parser("autorizar")
    s = sub.add_parser("subir")
    s.add_argument("--conservar", type=int, default=backup.CONSERVAR, help="copias a mantener")
    s.add_argument("--forzar", action="store_true", help="subir aunque no haya cambios")
    sub.add_parser("clave")
    d = sub.add_parser("descifrar")
    d.add_argument("origen")
    d.add_argument("salida", nargs="?")
    sub.add_parser("listar")
    r = sub.add_parser("restaurar")
    r.add_argument("nombre", nargs="?")
    c = sub.add_parser("restaurar-ca")
    c.add_argument("carpeta")
    c.add_argument("--forzar", action="store_true", help="pisar una carpeta que ya tiene ficheros")
    args = p.parse_args(argv)

    try:
        if args.orden == "autorizar":
            autorizar()
            return 0
        if args.orden == "clave":
            print("Añade esta línea a .env y guarda la clave también fuera de la Raspberry")
            print("(gestor de contraseñas): sin ella las copias no se pueden recuperar.\n")
            print(f"FINANZAS_CLAVE={secrets.token_urlsafe(32)}")
            return 0
        if args.orden == "descifrar":
            frase = backup.valor_de_entorno("FINANZAS_CLAVE")
            if not frase:
                raise ValueError("Falta FINANZAS_CLAVE (en .env o en el entorno)")
            origen = Path(args.origen)
            salida = Path(args.salida) if args.salida else origen.with_suffix("")
            cifrado.descifrar_fichero(origen, salida, frase)
            print(f"Descifrada en {salida} (base SQLite en claro: bórrala al terminar)")
            return 0
        cfg = backup.leer_config()
        if args.orden == "subir":
            res = backup.subir(RUTA_DB, cfg, args.conservar, forzar=args.forzar)
            if res["omitida"]:
                print("Sin cambios desde la última copia: no se sube nada (--forzar para subir).")
            else:
                print(f"Subida {res['nombre']} ({res['tamano'] / 1024:.0f} KiB)")
                telegram.avisar(f"✅ Backup OK: {res['nombre']} ({res['tamano'] / 1024:.0f} KiB)")
                for n in res["borradas"]:
                    print(f"  borrada la antigua {n}")
            carpeta = os.environ.get("FINANZAS_CA_DIR")
            if carpeta and Path(carpeta).is_dir():
                ca = backup_ca.subir(
                    Path(carpeta), RUTA_DB.with_name("caddy-ca.huella"), cfg, args.forzar
                )
                if not ca["omitida"]:
                    print(f"Subida {backup_ca.NOMBRE} ({ca['tamano'] / 1024:.0f} KiB)")
                    telegram.avisar(f"✅ CA de Caddy respaldada ({backup_ca.NOMBRE})")
        elif args.orden == "restaurar-ca":
            nombres = backup_ca.restaurar(Path(args.carpeta), cfg, args.forzar)
            print(f"CA de Caddy restaurada en {args.carpeta}: {', '.join(nombres)}")
        elif args.orden == "listar":
            for c in backup.listar(cfg):
                print(f"{c['nombre']}  {c['tamano'] / 1024:.0f} KiB")
        else:
            res = backup.restaurar(RUTA_DB, cfg, args.nombre)
            print(f"Restaurada {res['nombre']} en {RUTA_DB}")
            if res["anterior"]:
                print(f"La base anterior queda en {res['anterior']}")
    except (OSError, ValueError) as e:
        print(f"Error: {e}", file=sys.stderr)
        if args.orden == "subir":
            telegram.avisar(f"❌ Backup FALLIDO: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
