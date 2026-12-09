"""Exporta los pasivos a CSV (separador ',', decimales con punto, fechas AAAA-MM-DD).

- `resumen`: una fila por pasivo (importes del banco, 100 %, más el % mío y mi saldo).
- `calendario`: el cuadro de amortización de un préstamo, una fila por pago (los ya hechos y los
  previstos), con el saldo pendiente tras cada uno.
Trabajan sobre lo que devuelve `pasivos.listar`.
"""

import csv
import io
import re
from decimal import Decimal

COLUMNAS_RESUMEN = [
    "grupo", "nombre", "tipo", "importe", "fecha_inicio", "fecha_cierre", "porcentaje_mio",
    "interes_anual", "variable", "cuota", "saldo", "mi_saldo", "fin_estimado",
    "cuotas_pagadas", "capital_pagado", "intereses_pagados",
]
COLUMNAS_CUADRO = ["numero", "fecha", "tipo", "cuota", "capital", "intereses", "saldo", "estado"]


def _t(v) -> str:
    return "" if v is None else v.isoformat() if hasattr(v, "isoformat") else str(v)


def _csv(columnas, filas) -> str:
    salida = io.StringIO()
    w = csv.writer(salida, lineterminator="\n")
    w.writerow(columnas)
    w.writerows(filas)
    return salida.getvalue()


def resumen(lista: list[dict], grupo_id: int | None = None) -> str | None:
    """CSV con todos los pasivos (o solo los del grupo); None si no hay ninguno."""
    filas = []
    for p in lista:
        if grupo_id is not None and p["grupo_id"] != grupo_id:
            continue
        filas.append([
            p["grupo"], p["nombre"], p["tipo"], p["importe"], p["fecha_inicio"], p["fecha_cierre"],
            p["porcentaje"], p.get("interes"), int(p.get("variable", False)), p.get("cuota"),
            p["saldo"], (p["saldo"] * p["porcentaje"] / 100).quantize(Decimal("0.01")),
            p.get("fin_estimado"), p.get("cuotas_pagadas"), p.get("capital_pagado"),
            p.get("intereses_pagados"),
        ])
    return _csv(COLUMNAS_RESUMEN, [[_t(c) for c in f] for f in filas]) if filas else None


def cuadro(c: dict) -> str:
    """CSV con el cuadro de amortización de `pasivos.cuadro` (cifras del banco, 100 %)."""
    filas = [
        [f["numero"], f["fecha"], f["tipo"], f["cuota"], f["capital"], f["intereses"], f["saldo"],
         "pagada" if f["pagada"] else "prevista"]
        for f in c["filas"]
    ]
    return _csv(COLUMNAS_CUADRO, [[_t(x) for x in f] for f in filas])


def nombre_fichero(nombre: str, prefijo: str = "") -> str:
    limpio = re.sub(r'[\/:*?"<>|\x00-\x1f]', "_", f"{prefijo}{nombre}").strip(" .")
    return f"{limpio}.csv"
