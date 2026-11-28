"""Importa un CSV en el formato propio de la aplicación (el que genera `exportacion`).

Las operaciones van al grupo que se elige al importar (el CSV no lleva grupo). Un CSV puede
tener uno o varios instrumentos (las acciones se exportan juntas). Columnas: ver exportacion.py.

- Si un instrumento no existe se crea (con tipo, divisa, identificador y ticker_yahoo del CSV);
  si existe (mismo identificador o, sin identificador, mismo nombre) se reutiliza.
- Todo o nada: si falla cualquier fila, o alguna operación ya está en el grupo (misma fecha,
  tipo, cantidad, precio y comisión), no se escribe nada y se explica el motivo.
"""

import csv
from datetime import date
from pathlib import Path

from finanzas import compras, envios_red, exportacion, grupos, instrumentos, ventas
from finanzas.compras import _decimal

COLUMNAS = exportacion.COLUMNAS


def es_formato_propio(ruta: Path) -> bool:
    """¿La cabecera es la del formato propio?"""
    try:
        with open(ruta, encoding="utf-8-sig", newline="") as f:
            cabecera = next(csv.reader(f), [])
    except (OSError, UnicodeDecodeError, csv.Error):
        return False
    return [c.strip() for c in cabecera] == COLUMNAS


def _clave_instrumento(datos: dict) -> str:
    """Lo que identifica a un instrumento dentro del CSV: su identificador o, sin él, el nombre."""
    return datos["identificador"] or datos["nombre"].lower()


def leer_csv(ruta: Path) -> tuple[list[dict], list[dict]]:
    """Lee el CSV y devuelve (instrumentos, operaciones).

    Cada instrumento es un dict con nombre, tipo, identificador, ticker_yahoo y divisa; cada
    operación, un dict con linea, instrumento (su clave), operacion, fecha, cantidad, precio,
    y comision. Lanza ValueError con todos los problemas encontrados, uno por línea.
    """
    with open(ruta, encoding="utf-8-sig", newline="") as f:
        filas = [(n, r) for n, r in enumerate(csv.DictReader(f), start=2) if any(r.values())]
    errores, ops, vistos, nombres = [], [], {}, {}
    for n, r in filas:
        try:
            if None in r or None in r.values():
                raise ValueError("número de columnas incorrecto")
            tipo = instrumentos.normalizar_tipo(r["tipo_instrumento"])
            if tipo not in instrumentos.TIPOS:
                raise ValueError(f"tipo_instrumento no válido: {r['tipo_instrumento']!r}")
            divisa = r["divisa"].strip().upper()
            if len(divisa) != 3 or not divisa.isalpha():
                raise ValueError(f"divisa no válida: {r['divisa']!r}")
            nombre = r["instrumento"].strip()
            if not nombre:
                raise ValueError("falta el nombre del instrumento")
            datos = {
                "nombre": nombre,
                "tipo": tipo,
                "identificador": r["identificador"].strip().upper(),
                "ticker_yahoo": r["ticker_yahoo"].strip().upper(),
                "divisa": divisa,
            }
            clave = _clave_instrumento(datos)
            previo = vistos.setdefault(clave, datos)
            if previo != datos:
                raise ValueError(f"los datos del instrumento {nombre!r} no coinciden con los de filas anteriores")
            if nombres.setdefault(nombre.lower(), clave) != clave:
                raise ValueError(f"dos instrumentos distintos se llaman {nombre!r}")
            op = r["operacion"].strip()
            if op not in exportacion.OPERACIONES:
                raise ValueError(f"operacion no válida: {r['operacion']!r}")
            try:
                fecha = date.fromisoformat(r["fecha"].strip())
            except ValueError:
                raise ValueError(f"fecha no válida: {r['fecha']!r} (se espera AAAA-MM-DD)") from None
            cantidad = _decimal(r["cantidad"], "cantidad")
            comision = _decimal(r["comision"].strip() or "0", "comision", permitir_cero=True)
            if op == "envio_red":
                if r["precio"].strip():
                    raise ValueError("un envio_red no lleva precio")
                if comision > cantidad:
                    raise ValueError("la comisión no puede ser mayor que lo enviado")
                precio = None
            else:
                precio = _decimal(r["precio"], "precio")
            ops.append(
                {
                    "linea": n,
                    "instrumento": clave,
                    "operacion": op,
                    "fecha": fecha,
                    "cantidad": cantidad,
                    "precio": precio,
                    "comision": comision,
                }
            )
        except (ValueError, TypeError) as e:
            errores.append(f"línea {n}: {e}")
    if errores:
        raise ValueError("\n".join(errores))
    if not ops:
        raise ValueError("el CSV no tiene ninguna operación")
    return list(vistos.values()), ops


def _existente(conn, inst: dict):
    """El instrumento de la base que corresponde al del CSV, o None. ValueError si choca."""
    todos = instrumentos.listar(conn)
    por_nombre = next((i for i in todos if i["nombre"].lower() == inst["nombre"].lower()), None)
    if inst["identificador"]:
        encontrado = next((i for i in todos if i["identificador"] == inst["identificador"]), None)
    else:
        encontrado = por_nombre
    if encontrado is None:
        if por_nombre:
            raise ValueError(f"ya existe un instrumento llamado '{inst['nombre']}' con otro identificador")
        return None
    if encontrado["tipo"] != inst["tipo"] or encontrado["divisa"] != inst["divisa"]:
        raise ValueError(
            f"{encontrado['nombre']} ya existe como {encontrado['tipo']} en {encontrado['divisa']}, "
            f"y el CSV dice {inst['tipo']} en {inst['divisa']}"
        )
    return encontrado


def _clave_op(op: dict) -> tuple:
    return (op["operacion"], op["fecha"], op["cantidad"], op["precio"], op["comision"])


def preparar(conn, ruta: Path, grupo: str) -> dict:
    """Valida el CSV y calcula qué se importaría, sin escribir nada. Lanza ValueError si algo falla
    (también si alguna operación ya está en el grupo)."""
    grupo = grupo.strip()
    if not grupo:
        raise ValueError("falta el grupo")
    try:
        insts, ops = leer_csv(Path(ruta))
    except OSError as e:
        raise ValueError(f"no se puede leer {ruta}: {e.strerror}") from None
    g = grupos.obtener_por_nombre(conn, grupo)
    plan_insts, errores = [], []
    for datos in insts:
        try:
            existente = _existente(conn, datos)
        except ValueError as e:
            errores.append(str(e))
            continue
        mias = [o for o in ops if o["instrumento"] == _clave_instrumento(datos)]
        if existente and g:
            ya = {
                ("compra", o["fecha"], o["participaciones"], o["precio"], o["comision"])
                for o in compras.listar(conn, existente["id"], g["id"])
            }
            ya |= {
                ("venta", o["fecha"], o["participaciones"], o["precio"], o["comision"])
                for o in ventas.listar(conn, existente["id"], g["id"])
            }
            ya |= {
                ("envio_red", e["fecha"], e["enviado"], None, e["comision"])
                for e in envios_red.listar(conn, existente["id"], g["id"])
            }
            repetidas = [o["linea"] for o in mias if _clave_op(o) in ya]
            if repetidas:
                errores.append(
                    f"{existente['nombre']}: {len(repetidas)} operación(es) ya están en el grupo "
                    f"{g['nombre']} (líneas {', '.join(map(str, repetidas))})"
                )
        plan_insts.append(
            {
                "datos": datos,
                "id": existente["id"] if existente else None,
                "ticker_existente": existente["ticker_yahoo"] if existente else None,
                "nombre": existente["nombre"] if existente else datos["nombre"],
                "compras": [o for o in mias if o["operacion"] == "compra"],
                "ventas": [o for o in mias if o["operacion"] == "venta"],
                "envios": [o for o in mias if o["operacion"] == "envio_red"],
            }
        )
    if errores:
        raise ValueError("\n".join(errores) + "\nNo se importa nada.")
    return {"grupo": g["nombre"] if g else grupo, "instrumentos": plan_insts}


def aplicar(conn, plan: dict) -> None:
    """Escribe el plan; si algo falla deshace todo lo escrito y relanza el error."""
    creados, grupo_id, grupo_creado = [], None, False
    ids = {"compras": [], "ventas": [], "envios_red": []}
    try:
        grupo_id, grupo_creado = grupos.obtener_o_crear(conn, plan["grupo"])
        for p in plan["instrumentos"]:
            d = p["datos"]
            if p["id"] is None:
                p["id"] = instrumentos.anadir(
                    conn, d["nombre"], d["tipo"], d["divisa"], d["identificador"] or None, d["ticker_yahoo"] or None
                )
                creados.append(p["id"])
            elif d["ticker_yahoo"] and not p["ticker_existente"]:
                instrumentos.asignar_ticker_yahoo(conn, p["id"], d["ticker_yahoo"])
        # Primero todas las compras: las ventas y los envíos se comprueban contra ellas
        for p in plan["instrumentos"]:
            for o in p["compras"]:
                ids["compras"].append(
                    compras.anadir(conn, p["id"], o["fecha"], o["cantidad"], o["precio"], o["comision"], grupo_id)
                )
        for p in plan["instrumentos"]:
            for o in p["ventas"]:
                ids["ventas"].append(
                    ventas.anadir(conn, p["id"], o["fecha"], o["cantidad"], o["precio"], o["comision"], grupo_id)
                )
            for o in p["envios"]:
                ids["envios_red"].append(
                    envios_red.anadir(conn, p["id"], o["fecha"], o["cantidad"], o["comision"], grupo_id=grupo_id)
                )
    except Exception:
        conn.rollback()
        for tabla in ("envios_red", "ventas", "compras"):
            for id_ in ids[tabla]:
                conn.execute(f"DELETE FROM {tabla} WHERE id = ?", (id_,))
        conn.commit()
        for id_ in creados:
            instrumentos.borrar(conn, id_)
        if grupo_creado:
            grupos.borrar(conn, grupo_id)
        raise
    plan["grupo_creado"] = grupo_creado


def _totales(plan: dict) -> tuple[int, int, int]:
    ps = plan["instrumentos"]
    return tuple(sum(len(p[k]) for p in ps) for k in ("compras", "ventas", "envios"))


def resumen(plan: dict) -> str:
    c, v, e = _totales(plan)
    partes = [f"{c} compras"] + ([f"{v} ventas"] if v else []) + ([f"{e} envíos"] if e else [])
    ps = plan["instrumentos"]
    quien = ps[0]["nombre"] if len(ps) == 1 else f"{len(ps)} instrumentos"
    return f"{quien} [{plan['grupo']}]: " + ", ".join(partes)


def a_json(plan: dict) -> dict:
    """Lo que enseña la vista previa de la web (fechas ISO, números normales)."""

    def lista(ops):
        return [
            {
                "fecha": o["fecha"].isoformat(),
                "cantidad": float(o["cantidad"]),
                "precio": None if o["precio"] is None else float(o["precio"]),
                "comision": float(o["comision"]),
            }
            for o in ops
        ]

    return {
        "formato": "propio",
        "instrumentos": [
            {
                "nombre": p["nombre"],
                "existente": p["id"] is not None,
                "tipo": p["datos"]["tipo"],
                "divisa": p["datos"]["divisa"],
                "compras": lista(p["compras"]),
                "ventas": lista(p["ventas"]),
                "envios": lista(p["envios"]),
            }
            for p in plan["instrumentos"]
        ],
    }
