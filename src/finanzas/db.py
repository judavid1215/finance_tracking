"""Conexión a SQLite y definición de las tablas."""

import sqlite3
from pathlib import Path

_TABLAS = """
CREATE TABLE IF NOT EXISTS instrumentos (
    id      INTEGER PRIMARY KEY,
    nombre  TEXT NOT NULL UNIQUE COLLATE NOCASE,  -- sin repetidos (ignora mayúsculas)
    tipo    TEXT NOT NULL CHECK (tipo IN ('Fondo','ETF','Accion','Cripto','Plan_pensiones')),
    divisa  TEXT NOT NULL CHECK (length(divisa) = 3),
    -- Símbolo de Yahoo para precios e histórico, si no es el identificador (ej. 0P00009PQ4.F).
    ticker_yahoo TEXT CHECK (ticker_yahoo IS NULL OR length(ticker_yahoo) > 0)
    -- Más adelante: grupo_id INTEGER (nullable) para agrupar instrumentos.
);

-- Grupos para separar el objetivo de las operaciones (ej. Personal, Pension): un mismo
-- instrumento puede estar en varios grupos, con sus propias compras y ventas.
CREATE TABLE IF NOT EXISTS grupos (
    id      INTEGER PRIMARY KEY,
    nombre  TEXT NOT NULL UNIQUE COLLATE NOCASE CHECK (length(nombre) > 0)
);

-- Un identificador (ISIN, DGS o TICKER) identifica a un único instrumento: PK (tipo, valor).
CREATE TABLE IF NOT EXISTS identificadores (
    instrumento_id  INTEGER NOT NULL REFERENCES instrumentos(id) ON DELETE CASCADE,
    tipo            TEXT NOT NULL CHECK (tipo IN ('ISIN','DGS','TICKER')),
    valor           TEXT NOT NULL CHECK (length(valor) > 0),
    PRIMARY KEY (tipo, valor)
);
CREATE INDEX IF NOT EXISTS ix_identificadores_instrumento ON identificadores(instrumento_id);

-- participaciones, precio y comision van como TEXT (decimal exacto): REAL perdería precisión.
-- La comision está en la divisa del instrumento (la misma en que se compró). 0 = sin comisión.
CREATE TABLE IF NOT EXISTS compras (
    id              INTEGER PRIMARY KEY,
    instrumento_id  INTEGER NOT NULL REFERENCES instrumentos(id),
    grupo_id        INTEGER NOT NULL REFERENCES grupos(id),
    fecha           TEXT NOT NULL CHECK (date(fecha) = fecha),  -- AAAA-MM-DD
    participaciones TEXT NOT NULL CHECK (CAST(participaciones AS REAL) > 0),
    precio          TEXT NOT NULL CHECK (CAST(precio AS REAL) > 0),
    comision        TEXT NOT NULL DEFAULT '0' CHECK (CAST(comision AS REAL) >= 0)
);
CREATE INDEX IF NOT EXISTS ix_compras_instrumento ON compras(instrumento_id);

-- Mismas columnas que compras.
CREATE TABLE IF NOT EXISTS ventas (
    id              INTEGER PRIMARY KEY,
    instrumento_id  INTEGER NOT NULL REFERENCES instrumentos(id),
    grupo_id        INTEGER NOT NULL REFERENCES grupos(id),
    fecha           TEXT NOT NULL CHECK (date(fecha) = fecha),  -- AAAA-MM-DD
    participaciones TEXT NOT NULL CHECK (CAST(participaciones AS REAL) > 0),
    precio          TEXT NOT NULL CHECK (CAST(precio AS REAL) > 0),
    comision        TEXT NOT NULL DEFAULT '0' CHECK (CAST(comision AS REAL) >= 0)
);
CREATE INDEX IF NOT EXISTS ix_ventas_instrumento ON ventas(instrumento_id);

-- Envíos de un instrumento (hoy, bitcoin) a una billetera propia. El envío no es una venta: solo
-- cuenta la comisión de red, que sale de la posición como una venta sin ingreso (el coste medio no
-- cambia). `enviado` es lo que sale del exchange (incluye la comisión); a la billetera llega
-- enviado - comision. Cantidades en la unidad del instrumento (BTC), como TEXT decimal.
CREATE TABLE IF NOT EXISTS envios_red (
    id              INTEGER PRIMARY KEY,
    instrumento_id  INTEGER NOT NULL REFERENCES instrumentos(id),
    grupo_id        INTEGER NOT NULL REFERENCES grupos(id),
    fecha           TEXT NOT NULL CHECK (date(fecha) = fecha),  -- AAAA-MM-DD
    enviado         TEXT NOT NULL CHECK (CAST(enviado AS REAL) > 0),
    comision        TEXT NOT NULL CHECK (CAST(comision AS REAL) >= 0
                                         AND CAST(comision AS REAL) <= CAST(enviado AS REAL)),
    direccion       TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_envios_red_instrumento ON envios_red(instrumento_id);

-- Precio de mercado de un instrumento en una fecha (a mano). Uno por instrumento y día.
CREATE TABLE IF NOT EXISTS precios (
    id              INTEGER PRIMARY KEY,
    instrumento_id  INTEGER NOT NULL REFERENCES instrumentos(id) ON DELETE CASCADE,
    fecha           TEXT NOT NULL CHECK (date(fecha) = fecha),  -- AAAA-MM-DD
    precio          TEXT NOT NULL CHECK (CAST(precio AS REAL) > 0),
    UNIQUE (instrumento_id, fecha)
);

-- Precio durante el día de ETFs, acciones y cripto (cotizan minuto a minuto). `momento` es UTC
-- ('AAAA-MM-DDTHH:MM:SSZ'), la hora de la barra de Yahoo (no la del reloj local). Los ticks
-- recientes se guardan tal cual; los de más de 48 h se compactan a uno por hora (ver mercado.py).
CREATE TABLE IF NOT EXISTS precios_mercado (
    instrumento_id  INTEGER NOT NULL REFERENCES instrumentos(id) ON DELETE CASCADE,
    momento         TEXT NOT NULL CHECK (momento GLOB '????-??-??T??:??:??Z'),
    precio          TEXT NOT NULL CHECK (CAST(precio AS REAL) > 0),
    PRIMARY KEY (instrumento_id, momento)
);

-- Tipo de cambio a euros: cuántos EUR vale 1 unidad de la divisa en esa fecha (ej. USD 0.92).
CREATE TABLE IF NOT EXISTS tipos_cambio (
    divisa  TEXT NOT NULL CHECK (length(divisa) = 3 AND divisa != 'EUR'),
    fecha   TEXT NOT NULL CHECK (date(fecha) = fecha),  -- AAAA-MM-DD
    tasa    TEXT NOT NULL CHECK (CAST(tasa AS REAL) > 0),
    PRIMARY KEY (divisa, fecha)
);

-- Pasivos (deudas) de un grupo. 'Prestamo' (hipoteca, préstamo personal): cuota mensual
-- calculada por la app (sistema francés) desde fecha_inicio; 'Pignoracion': importe fijo sin
-- cuotas hasta que se marca como terminada (fecha_cierre). Importes como TEXT decimal.
CREATE TABLE IF NOT EXISTS pasivos (
    id            INTEGER PRIMARY KEY,
    nombre        TEXT NOT NULL UNIQUE COLLATE NOCASE CHECK (length(nombre) > 0),
    grupo_id      INTEGER NOT NULL REFERENCES grupos(id),
    tipo          TEXT NOT NULL CHECK (tipo IN ('Prestamo','Pignoracion')),
    importe       TEXT NOT NULL CHECK (CAST(importe AS REAL) > 0),
    fecha_inicio  TEXT NOT NULL CHECK (date(fecha_inicio) = fecha_inicio),
    plazo_meses   INTEGER CHECK (plazo_meses IS NULL OR plazo_meses > 0),
    variable      INTEGER NOT NULL DEFAULT 0 CHECK (variable IN (0, 1)),
    fecha_cierre  TEXT CHECK (fecha_cierre IS NULL OR date(fecha_cierre) = fecha_cierre),
    -- Parte de la deuda que es mía (%), p. ej. 85 en una hipoteca compartida. Los importes del
    -- pasivo son siempre los del banco (100 %); el % solo se aplica al sumar deuda y patrimonio.
    porcentaje    TEXT NOT NULL DEFAULT '100'
                  CHECK (CAST(porcentaje AS REAL) > 0 AND CAST(porcentaje AS REAL) <= 100)
);

-- Interés anual (%) de un préstamo desde una fecha: uno al inicio y, si es variable, los cambios.
CREATE TABLE IF NOT EXISTS pasivos_intereses (
    pasivo_id  INTEGER NOT NULL REFERENCES pasivos(id) ON DELETE CASCADE,
    desde      TEXT NOT NULL CHECK (date(desde) = desde),
    interes    TEXT NOT NULL CHECK (CAST(interes AS REAL) >= 0),
    PRIMARY KEY (pasivo_id, desde)
);

-- 'Cuota' (capital + intereses) las genera la app; 'Extraordinaria' (solo capital) la mete el
-- usuario, con modo 'plazo' (misma cuota, termina antes) o 'cuota' (mismo plazo, cuota menor).
CREATE TABLE IF NOT EXISTS pasivos_movimientos (
    id         INTEGER PRIMARY KEY,
    pasivo_id  INTEGER NOT NULL REFERENCES pasivos(id) ON DELETE CASCADE,
    fecha      TEXT NOT NULL CHECK (date(fecha) = fecha),
    tipo       TEXT NOT NULL CHECK (tipo IN ('Cuota','Extraordinaria')),
    capital    TEXT NOT NULL CHECK (CAST(capital AS REAL) >= 0),
    intereses  TEXT NOT NULL DEFAULT '0' CHECK (CAST(intereses AS REAL) >= 0),
    modo       TEXT CHECK (modo IS NULL OR modo IN ('plazo','cuota'))
);
CREATE INDEX IF NOT EXISTS ix_pasivos_mov ON pasivos_movimientos(pasivo_id, fecha);

-- Ajustes sueltos de la app (clave -> valor como texto). Hoy: 'ingresos_mensuales' (euros netos al
-- mes), solo para el ratio cuota/ingresos de la pestaña Pasivos.
CREATE TABLE IF NOT EXISTS ajustes (
    clave  TEXT PRIMARY KEY,
    valor  TEXT NOT NULL
);

-- Acceso a la web. Solo se guarda el hash (scrypt con sal) de la contraseña, nunca ella.
CREATE TABLE IF NOT EXISTS usuarios (
    id       INTEGER PRIMARY KEY,
    usuario  TEXT NOT NULL UNIQUE CHECK (length(usuario) > 0),
    hash     TEXT NOT NULL
);
"""

_VISTAS = """
-- Vistas para consultar en DB Browser. Se recrean en cada conexión para que los cambios
-- de definición se apliquen también a bases ya existentes.
DROP VIEW IF EXISTS compras_detalle;
CREATE VIEW compras_detalle AS
SELECT c.id,
       i.nombre AS instrumento,
       d.valor AS isin,
       g.nombre AS grupo,
       strftime('%d-%m-%Y', c.fecha) AS fecha,
       c.participaciones,
       c.precio,
       c.comision
FROM compras c
JOIN instrumentos i ON i.id = c.instrumento_id
JOIN grupos g ON g.id = c.grupo_id
LEFT JOIN identificadores d ON d.instrumento_id = i.id AND d.tipo = 'ISIN'
ORDER BY c.fecha, c.id;

DROP VIEW IF EXISTS ventas_detalle;
CREATE VIEW ventas_detalle AS
SELECT v.id,
       i.nombre AS instrumento,
       d.valor AS isin,
       g.nombre AS grupo,
       strftime('%d-%m-%Y', v.fecha) AS fecha,
       v.participaciones,
       v.precio,
       v.comision
FROM ventas v
JOIN instrumentos i ON i.id = v.instrumento_id
JOIN grupos g ON g.id = v.grupo_id
LEFT JOIN identificadores d ON d.instrumento_id = i.id AND d.tipo = 'ISIN'
ORDER BY v.fecha, v.id;

DROP VIEW IF EXISTS envios_red_detalle;
CREATE VIEW envios_red_detalle AS
SELECT e.id,
       i.nombre AS instrumento,
       g.nombre AS grupo,
       strftime('%d-%m-%Y', e.fecha) AS fecha,
       e.enviado,
       e.comision,
       e.direccion
FROM envios_red e
JOIN instrumentos i ON i.id = e.instrumento_id
JOIN grupos g ON g.id = e.grupo_id
ORDER BY e.fecha, e.id;

-- Ticks de ETFs, acciones y cripto: los más recientes primero. momento_utc es el guardado y
-- hora_local el mismo instante en la hora de este ordenador.
DROP VIEW IF EXISTS precios_mercado_detalle;
CREATE VIEW precios_mercado_detalle AS
SELECT i.nombre AS instrumento,
       d.valor AS identificador,
       i.tipo,
       i.divisa,
       strftime('%d-%m-%Y %H:%M:%S', p.momento) AS momento_utc,
       strftime('%d-%m-%Y %H:%M:%S', p.momento, 'localtime') AS hora_local,
       p.precio
FROM precios_mercado p
JOIN instrumentos i ON i.id = p.instrumento_id
LEFT JOIN identificadores d ON d.instrumento_id = i.id
ORDER BY i.nombre, p.momento DESC;

DROP VIEW IF EXISTS identificadores_detalle;
CREATE VIEW identificadores_detalle AS
SELECT i.nombre AS instrumento, d.tipo, d.valor
FROM identificadores d JOIN instrumentos i ON i.id = d.instrumento_id
ORDER BY i.nombre;
"""


def conectar(ruta: str | Path) -> sqlite3.Connection:
    """Abre la base (la crea si no existe) y asegura que las tablas existen."""
    Path(ruta).parent.mkdir(parents=True, exist_ok=True)  # crea la carpeta si no existe
    conn = sqlite3.connect(ruta)
    conn.row_factory = sqlite3.Row  # las filas se leen por nombre: fila["nombre"]
    # SQLite no aplica las claves foráneas salvo que se pida en cada conexión.
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(_TABLAS)
    _comprobar_grupos(conn, ruta)
    _anadir_comision_si_falta(conn)
    _anadir_ticker_yahoo_si_falta(conn)
    _anadir_porcentaje_si_falta(conn)
    conn.executescript(_VISTAS)
    return conn


def _comprobar_grupos(conn: sqlite3.Connection, ruta) -> None:
    """Las bases anteriores a los grupos no se migran: hay que empezar una nueva."""
    for tabla in ("compras", "ventas"):
        columnas = [c["name"] for c in conn.execute(f"PRAGMA table_info({tabla})")]
        if "grupo_id" not in columnas:
            conn.close()
            raise ValueError(
                f"La base {ruta} es anterior a los grupos (a {tabla} le falta grupo_id): "
                "bórrala y vuelve a importar los datos"
            )


def _anadir_porcentaje_si_falta(conn: sqlite3.Connection) -> None:
    """Bases creadas antes del % de deuda: añade la columna (los pasivos viejos, al 100 %)."""
    columnas = [c["name"] for c in conn.execute("PRAGMA table_info(pasivos)")]
    if "porcentaje" not in columnas:
        conn.execute(
            "ALTER TABLE pasivos ADD COLUMN porcentaje TEXT NOT NULL DEFAULT '100' "
            "CHECK (CAST(porcentaje AS REAL) > 0 AND CAST(porcentaje AS REAL) <= 100)"
        )
        conn.commit()


def _anadir_ticker_yahoo_si_falta(conn: sqlite3.Connection) -> None:
    """Bases creadas antes de existir ticker_yahoo: añade la columna (las filas viejas, sin él)."""
    columnas = [c["name"] for c in conn.execute("PRAGMA table_info(instrumentos)")]
    if "ticker_yahoo" not in columnas:
        conn.execute(
            "ALTER TABLE instrumentos ADD COLUMN ticker_yahoo TEXT "
            "CHECK (ticker_yahoo IS NULL OR length(ticker_yahoo) > 0)"
        )
        conn.commit()


def _anadir_comision_si_falta(conn: sqlite3.Connection) -> None:
    """Bases creadas antes de existir las comisiones: añade la columna (las filas viejas, a 0)."""
    for tabla in ("compras", "ventas"):
        columnas = [c["name"] for c in conn.execute(f"PRAGMA table_info({tabla})")]
        if "comision" not in columnas:
            conn.execute(
                f"ALTER TABLE {tabla} ADD COLUMN comision "
                "TEXT NOT NULL DEFAULT '0' CHECK (CAST(comision AS REAL) >= 0)"
            )
    conn.commit()
