"""Importa el historial de transacciones de Bitvavo (CSV) a un instrumento Bitcoin.

Uso:
    from finanzas.importacion_bitvavo import importar_csv
    importar_csv(r"C:\\ruta\\bitvavo historial.csv", grupo="Cartera inversiones")

Columnas usadas: Date, Time, Type, Currency, Amount, Quote Price, Received / Paid Currency,
Received / Paid Amount, Fee currency, Fee amount, Status, Address.

- `buy` de BTC -> una compra (precio = Quote Price). Su comisión es la de Bitvavo más la de los
  ingresos de EUR hechos desde la compra anterior (esas comisiones, normalmente un 1 % en los
  ingresos con tarjeta, son parte del coste de comprar bitcoin).
- `withdrawal` de BTC -> un envío a la billetera propia (tabla envios_red). No es una venta: solo
  su comisión de red sale de la posición. `Amount` de Bitvavo ya incluye la comisión.
- `deposit` de EUR -> no se importa; solo se aprovecha su comisión (ver arriba).
- Las filas que no están Completed se ignoran. Cualquier otro tipo o moneda (ventas, otras
  cripto) da error: aún no están soportados y no hay que importarlos a medias.
- El instrumento es el Bitcoin existente (cripto en EUR con identificador BTC-EUR o llamado
  "Bitcoin"); si no hay, se crea.
- Se puede reimportar un CSV solapado: lo que ya está (misma fecha y cantidades) se salta.
- Todo o nada: un error en cualquier fila no escribe nada.
"""

import csv
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

from finanzas import compras, db, envios_red, grupos, instrumentos

RUTA_DB = Path(__file__).resolve().parents[2] / "data" / "finanzas.sqlite3"
NOMBRE = "Bitcoin"
IDENTIFICADOR = "BTC-EUR"
DECIMALES = Decimal("0.00000001")  # el máximo que admiten participaciones, precio y comisión

COLUMNAS = [
    "Date",
    "Time",
    "Type",
    "Currency",
    "Amount",
    "Quote Price",
    "Received / Paid Currency",
    "Fee currency",
    "Fee amount",
    "Status",
    "Address",
]


def es_bitvavo(ruta: Path) -> bool:
    """¿Es un CSV de historial de Bitvavo? (cabecera con Quote Currency y Fee amount)."""
    try:
        with open(ruta, encoding="utf-8-sig", newline="") as f:
            cabecera = next(csv.reader(f), [])
    except (OSError, UnicodeDecodeError, csv.Error):
        return False
    return "Received / Paid Currency" in cabecera and "Fee amount" in cabecera


def _numero(texto: str, campo: str) -> Decimal:
    try:
        d = Decimal(texto.strip() or "0")
    except InvalidOperation:
        raise ValueError(f"{campo}: número no válido: {texto!r}") from None
    if not d.is_finite():
        raise ValueError(f"{campo}: número no válido: {texto!r}")
    # Bitvavo a veces arrastra ruido de coma flotante (0.0024641300000000002): se redondea.
    return d.quantize(DECIMALES, ROUND_HALF_UP)


def leer_csv(ruta: Path) -> tuple[list[dict], list[dict], Decimal, int]:
    """Lee el CSV y devuelve (compras, envios, comisión_de_ingresos_sin_compra, ignoradas).

    Lanza ValueError con todos los problemas encontrados, uno por línea.
    """
    with open(ruta, encoding="utf-8-sig", newline="") as f:
        lector = csv.DictReader(f)
        faltan = [c for c in COLUMNAS if c not in (lector.fieldnames or [])]
        if faltan:
            raise ValueError(f"faltan columnas en el CSV de Bitvavo: {', '.join(faltan)}")
        filas = [(n, r) for n, r in enumerate(lector, start=2) if any(r.values())]
    filas.sort(key=lambda x: (x[1]["Date"], x[1]["Time"]))  # el CSV viene del más nuevo al más viejo

    ops_compras, ops_envios, errores = [], [], []
    pendiente = Decimal(0)  # comisión de ingresos aún sin repartir
    ignoradas = 0
    for n, r in filas:
        try:
            if r["Status"] != "Completed":
                ignoradas += 1
                continue
            tipo, moneda = r["Type"], r["Currency"]
            try:
                fecha = date.fromisoformat(r["Date"])
            except ValueError:
                raise ValueError(f"fecha no válida: {r['Date']!r}") from None
            comision = _numero(r["Fee amount"], "Fee amount")
            if tipo == "deposit" and moneda == "EUR":
                if comision and r["Fee currency"] != "EUR":
                    raise ValueError(f"comisión de ingreso en {r['Fee currency']}, no en EUR")
                pendiente += comision
            elif tipo == "buy" and moneda == "BTC":
                if r["Quote Price"] == "" or r["Received / Paid Currency"] != "EUR":
                    raise ValueError("la compra no está pagada en EUR")
                if comision and r["Fee currency"] != "EUR":
                    raise ValueError(f"comisión de compra en {r['Fee currency']}, no en EUR")
                cantidad = _numero(r["Amount"], "Amount")
                precio = _numero(r["Quote Price"], "Quote Price")
                if cantidad <= 0 or precio <= 0:
                    raise ValueError("cantidad y precio deben ser mayores que 0")
                ops_compras.append(
                    {
                        "linea": n,
                        "fecha": fecha,
                        "cantidad": cantidad,
                        "precio": precio,
                        "comision_bitvavo": comision,
                        "comision_ingresos": pendiente,
                        "comision": comision + pendiente,
                    }
                )
                pendiente = Decimal(0)
            elif tipo == "withdrawal" and moneda == "BTC":
                if r["Fee currency"] != "BTC":
                    raise ValueError(f"comisión de envío en {r['Fee currency']}, no en BTC")
                enviado = abs(_numero(r["Amount"], "Amount"))
                if enviado == 0 or comision > enviado:
                    raise ValueError("el envío es 0 o su comisión supera lo enviado")
                ops_envios.append(
                    {
                        "linea": n,
                        "fecha": fecha,
                        "enviado": enviado,
                        "comision": comision,
                        "direccion": r["Address"].strip(),
                    }
                )
            else:
                raise ValueError(f"tipo no soportado todavía: {tipo} de {moneda}")
        except ValueError as e:
            errores.append(f"línea {n}: {e}")
    if errores:
        raise ValueError("\n".join(errores))
    return ops_compras, ops_envios, pendiente, ignoradas


def _instrumento(conn) -> dict | None:
    for i in instrumentos.listar(conn):
        if i["tipo"] == "Cripto" and (
            i["identificador"] == IDENTIFICADOR or i["nombre"].lower() == NOMBRE.lower()
        ):
            if i["divisa"] != "EUR":
                raise ValueError(f"el instrumento {i['nombre']} está en {i['divisa']}, no en EUR")
            return i
    return None


def preparar(conn, ruta: Path, grupo: str) -> dict:
    """Lee el CSV y calcula qué se importaría, sin escribir nada. Lanza ValueError si algo falla."""
    grupo = grupo.strip()
    if not grupo:
        raise ValueError("falta el grupo")
    try:
        ops_compras, ops_envios, sin_compra, ignoradas = leer_csv(Path(ruta))
    except OSError as e:
        raise ValueError(f"no se puede leer {ruta}: {e.strerror}") from None
    if not ops_compras and not ops_envios:
        raise ValueError("el CSV no tiene ninguna compra ni envío de bitcoin")

    inst = _instrumento(conn)
    g = grupos.obtener_por_nombre(conn, grupo)
    ya_compras, ya_envios = [], []
    if inst and g:
        ya_compras = compras.listar(conn, inst["id"], g["id"])
        ya_envios = envios_red.listar(conn, inst["id"], g["id"])
    repetidas = 0
    nuevas_compras, nuevos_envios = [], []
    for o in ops_compras:
        if any(
            c["fecha"] == o["fecha"]
            and c["participaciones"] == o["cantidad"]
            and c["precio"] == o["precio"]
            for c in ya_compras
        ):
            repetidas += 1
        else:
            nuevas_compras.append(o)
    for o in ops_envios:
        if any(
            e["fecha"] == o["fecha"] and e["enviado"] == o["enviado"] and e["comision"] == o["comision"]
            for e in ya_envios
        ):
            repetidas += 1
        else:
            nuevos_envios.append(o)
    return {
        "grupo": g["nombre"] if g else grupo,
        "instrumento_id": inst["id"] if inst else None,
        "compras": nuevas_compras,
        "envios": nuevos_envios,
        "repetidas": repetidas,
        "comision_ingresos_sin_compra": sin_compra,
        "ignoradas": ignoradas,
    }


def aplicar(conn, plan: dict) -> None:
    """Escribe el plan; si algo falla deshace todo lo escrito y relanza el error."""
    inst_id, inst_creado, grupo_id, grupo_creado = plan["instrumento_id"], False, None, False
    compras_ids, envios_ids = [], []
    try:
        grupo_id, grupo_creado = grupos.obtener_o_crear(conn, plan["grupo"])
        if inst_id is None:
            inst_id = instrumentos.anadir(conn, NOMBRE, "Cripto", "EUR", IDENTIFICADOR)
            inst_creado = True
        for o in plan["compras"]:
            compras_ids.append(
                compras.anadir(
                    conn, inst_id, o["fecha"], o["cantidad"], o["precio"], o["comision"], grupo_id
                )
            )
        for o in plan["envios"]:  # después de todas las compras: se comprueba la posición
            envios_ids.append(
                envios_red.anadir(
                    conn, inst_id, o["fecha"], o["enviado"], o["comision"], o["direccion"], grupo_id
                )
            )
    except Exception:
        for id_ in envios_ids:
            envios_red.borrar(conn, id_)
        for id_ in compras_ids:
            conn.execute("DELETE FROM compras WHERE id = ?", (id_,))
        conn.commit()
        if inst_creado:
            instrumentos.borrar(conn, inst_id)
        if grupo_creado:
            grupos.borrar(conn, grupo_id)
        raise
    plan["grupo_creado"] = grupo_creado


def resumen(plan: dict) -> str:
    """Texto con lo que se importa (o se ha importado)."""
    cs, es = plan["compras"], plan["envios"]
    lineas = [f"[{plan['grupo']}] {len(cs)} compras de BTC y {len(es)} envíos a la billetera"]
    if cs:
        lineas.append(
            f"  comprado: {sum(c['cantidad'] for c in cs)} BTC, "
            f"comisión Bitvavo {sum(c['comision_bitvavo'] for c in cs):.2f} EUR + "
            f"comisión de ingresos {sum(c['comision_ingresos'] for c in cs):.2f} EUR "
            "(sumada a la compra posterior)"
        )
    if es:
        lineas.append(
            f"  enviado: {sum(e['enviado'] for e in es)} BTC; comisión de red "
            f"{sum(e['comision'] for e in es)} BTC (sale de la posición, no es una venta)"
        )
    if plan["repetidas"]:
        lineas.append(f"  {plan['repetidas']} operaciones ya estaban y se saltan")
    if plan["ignoradas"]:
        lineas.append(f"  {plan['ignoradas']} filas sin estado Completed ignoradas")
    if plan["comision_ingresos_sin_compra"]:
        lineas.append(
            f"  AVISO: {plan['comision_ingresos_sin_compra']} EUR de comisión de ingresos sin "
            "compra posterior: no se importa (se sumará cuando haya una compra)"
        )
    return "\n".join(lineas)


def a_json(plan: dict) -> dict:
    """Lo que enseña la vista previa de la web: compras y envíos nuevos (fechas ISO, números
    normales), cuántas operaciones ya estaban y un texto con los avisos."""
    notas = []
    if plan["ignoradas"]:
        notas.append(f"Se ignoran {plan['ignoradas']} filas que no están Completed.")
    if plan["comision_ingresos_sin_compra"]:
        notas.append(
            f"{plan['comision_ingresos_sin_compra']} EUR de comisión de ingresos no tienen "
            "compra posterior y no se importan."
        )
    return {
        "formato": "bitvavo",
        "compras": [
            {
                "fecha": o["fecha"].isoformat(),
                "participaciones": float(o["cantidad"]),
                "precio": float(o["precio"]),
                "comision": float(o["comision"]),
            }
            for o in plan["compras"]
        ],
        "envios": [
            {
                "fecha": o["fecha"].isoformat(),
                "enviado": float(o["enviado"]),
                "comision": float(o["comision"]),
            }
            for o in plan["envios"]
        ],
        "repetidas": plan["repetidas"],
        "ignoradas": plan["ignoradas"],
        "nota": " ".join(notas),
    }


def importar_csv(
    ruta: str | Path,
    grupo: str,
    ruta_db: str | Path = RUTA_DB,
    solo_ver: bool = False,
) -> dict:
    """Importa el CSV de Bitvavo, imprime un resumen y devuelve el plan.

    `grupo` es obligatorio: el grupo al que van las operaciones (se crea si no existe).
    Con `solo_ver` no se escribe nada. Lanza ValueError sin escribir nada si el CSV tiene algún problema.
    """
    conn = db.conectar(ruta_db)
    try:
        plan = preparar(conn, Path(ruta), grupo)
        if not solo_ver:
            aplicar(conn, plan)
    finally:
        conn.close()
    print(resumen(plan))
    print("Hecho." if not solo_ver else "Solo revisado: no se ha escrito nada.")
    return plan
