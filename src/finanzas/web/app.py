"""API y página web de solo lectura.

- GET /                 la página (static/index.html)
- GET /api/opciones     grupos e instrumentos con operaciones (y en qué grupos), para los selectores
- GET /api/estado       cuándo se actualizaron los precios por última vez (ISO UTC o null)
- GET /api/evolucion    ?periodo=1D|1S|1M|1A|YTD|MAX &grupo=<id> &instrumento=<id>
                        (incluye las compras del periodo, para marcarlas en el gráfico; todo va en la divisa
                        de "divisa": la del instrumento si todos los elegidos comparten una, si no EUR)
- GET /api/analisis     ?granularidad=mes|anio &grupo=<id> &tipo=<Fondo|ETF|...> &instrumento=<id>
                        ganancia por mes o año de lo elegido ("filas"), en la divisa de "divisa" (ver
                        /api/evolucion). Con &hijos=1 añade, si no es un instrumento, el mismo análisis
                        de cada elemento del nivel siguiente ("hijos": grupo > tipo > instrumento).
                        "flujo": aportado, vendido y neto por periodo, siempre en euros
- GET /api/analisis/desglose  ?periodo=2026-03|2026 &grupo= &tipo= &instrumento=
                        cómo se reparte ese periodo entre los instrumentos: flujo (en euros) y
                        rentabilidad (en "divisa", la del conjunto), con su parte del total
- GET /api/operaciones  grupos > instrumentos (con su tipo) > operaciones (compras y ventas, con su id), para la pestaña Operaciones
- POST /api/operaciones  añade una compra o venta; DELETE /api/operaciones/<tipo>/<id> la borra
  PUT /api/operaciones/<tipo>/<id>  edita fecha, participaciones, precio y comisión
- POST /api/grupos  (JSON: nombre) crea un grupo; DELETE /api/grupos/<id> lo borra si está vacío (con ?con_operaciones=1, también sus operaciones)
- POST /api/instrumentos  (JSON: nombre, tipo, divisa, identificador, ticker_yahoo) crea un instrumento
  o reutiliza el que ya tenga ese identificador
- DELETE /api/instrumentos/<id>  borra el instrumento con todas sus operaciones y precios
- POST /api/instrumentos/<id>/mover  (JSON: origen, destino = ids de grupo) pasa todas sus operaciones
  del grupo de origen al de destino (si el destino ya lo tiene, se suman)
- GET /api/instrumentos/<id>/exportar?grupo=<id>  descarga un CSV con las operaciones del instrumento
  en ese grupo (formato propio, reimportable)
- GET /api/grupos/<id>/exportar?tipo=Accion  un solo CSV con todos los instrumentos de ese tipo del grupo
- POST /api/importar/vista-previa  (multipart: archivo, grupo) lee un CSV sin guardar: de órdenes de
  MyInvestor (un fondo), de Flex Query de Interactive Brokers (acciones, formato "ibkr"), el
  historial de Bitvavo (bitcoin: compras y envíos a la billetera, formato "bitvavo") o el
  formato propio exportado por la app (formato "propio")
  POST /api/importar  (multipart: archivo, grupo, nombre, ticker_yahoo) lo importa al grupo
- GET /api/pasivos  pasivos (préstamos y pignoraciones) por grupo, con saldo, cuota, interés y
  movimientos; al pedirlo se generan las cuotas mensuales que falten
  GET /api/pasivos/<id>/cuadro  cuadro de amortización completo (pagado y previsto, con saldo)
  PUT /api/pasivos/<id>  edita nombre, grupo, importe, inicio (y interés, años, variable) y recalcula todo
  POST /api/pasivos  (JSON: tipo "Prestamo"|"Pignoracion", nombre, grupo, importe, fecha_inicio y,
  en préstamos, interes, anios, variable); DELETE /api/pasivos/<id> lo borra
  POST /api/pasivos/<id>/extraordinaria  (fecha, importe, modo "plazo"|"cuota");
  PUT /api/pasivos/<id>/movimientos/<mov> la edita (fecha, importe, modo); DELETE la quita
  POST /api/pasivos/<id>/interes  (desde, interes) y DELETE /api/pasivos/<id>/interes/<desde>
  POST /api/pasivos/<id>/cerrar  (fecha, opcional: hoy) y POST /api/pasivos/<id>/reabrir
- GET /api/aportacion/<id>  evolución de una compra concreta, en la divisa del instrumento
- Herramientas: POST /api/herramientas/resumen/<diario|semanal|mensual> envía ese resumen por Telegram
  ahora; POST /api/herramientas/copia sube una copia a Dropbox ahora (si el servidor la ofrece)

Las cantidades salen como números normales (float): son solo para dibujar el gráfico; los
cálculos siguen haciéndose en Decimal.
"""

import io
import sqlite3
import tempfile
import time
from datetime import date, datetime, timedelta
from pathlib import Path

from flask import Flask, abort, jsonify, request, send_file, session
from werkzeug.middleware.proxy_fix import ProxyFix

from finanzas import (
    acceso,
    analisis,
    aportacion,
    compras,
    db,
    evolucion,
    grupos as grupos_,
    exportacion,
    importacion,
    importacion_bitvavo,
    importacion_ibkr,
    importacion_propia,
    instrumentos,
    mercado,
    pasivos,
    pasivos_exportacion,
    periodos,
    posicion,
    resumen,
    telegram,
    ventas,
    version,
)


ESPERA_RESUMEN = 10  # segundos mínimos entre dos envíos manuales del mismo resumen


def _num(x):
    return None if x is None else float(x)


def _entero(nombre: str) -> int | None:
    valor = request.args.get(nombre)
    if valor in (None, "", "todos"):
        return None
    try:
        return int(valor)
    except ValueError:
        abort(400, f"'{nombre}' debe ser un número")


def crear_app(
    ruta_db: str | Path,
    hoy=date.today,
    actualizado=lambda: None,
    tras_importar=lambda: None,
    tras_operacion=lambda: None,
    copia_ahora=None,
    secreto: str | None = None,
    limite=None,
    detras_de_proxy: bool = False,
) -> Flask:
    """`hoy` es una función (para poder fijar la fecha en los tests). `actualizado` devuelve
    cuándo se actualizaron los precios por última vez (texto ISO en UTC) o None si no se sabe.
    `tras_importar` se llama después de importar un CSV (sin argumentos, ya con los datos
    guardados): el servidor lo usa para bajar enseguida el histórico y los precios del fondo.
    `tras_operacion` se llama después de crear, editar o borrar una compra o venta (el servidor
    lo usa para lanzar la copia de seguridad). `copia_ahora` hace una copia a Dropbox al momento
    y devuelve {nombre, tamano} (None: el servidor no la ofrece, p. ej. con una base de prueba).
    `secreto` activa el acceso con usuario y contraseña
    (firma las cookies de sesión): sin él no se pide login, solo para los tests. `limite` es el
    LimiteIntentos del login (un límite nuevo por defecto). `detras_de_proxy`: la app solo es
    alcanzable a través de un proxy HTTPS de confianza (Caddy): se toma de él la IP real del
    cliente (para el límite de intentos) y la cookie de sesión pasa a ser solo-HTTPS."""
    app = Flask(__name__, static_folder="static", static_url_path="/static")
    if detras_de_proxy:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    def abrir():
        return db.conectar(str(ruta_db))

    @app.after_request
    def sin_cache(resp):
        # Los datos financieros no se guardan en la caché del navegador: tras cerrar sesión, el
        # botón "atrás" no puede enseñarlos.
        if request.path.startswith("/api/"):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    def _registrar(texto: str) -> None:
        print(f"[acceso] {datetime.now():%Y-%m-%d %H:%M:%S} {texto}", flush=True)

    if secreto:
        app.secret_key = secreto
        app.config.update(
            SESSION_COOKIE_HTTPONLY=True,
            SESSION_COOKIE_SAMESITE="Strict",
            SESSION_COOKIE_SECURE=detras_de_proxy,
            PERMANENT_SESSION_LIFETIME=timedelta(days=7),
        )
        intentos = limite or acceso.LimiteIntentos()
        publicas = {"/api/login", "/api/sesion"}

        def _sesion_ok() -> bool:
            conn = abrir()
            try:
                return acceso.sesion_valida(conn, session.get("usuario"), session.get("v"))
            finally:
                conn.close()

        @app.before_request
        def exigir_login():
            if request.path.startswith("/api/") and request.path not in publicas:
                if not _sesion_ok():
                    return jsonify({"error": "Sesión no iniciada"}), 401

        @app.get("/api/sesion")
        def sesion_actual():
            ok = _sesion_ok()
            return jsonify(
                {
                    "autenticado": ok,
                    "usuario": session.get("usuario") if ok else None,
                    "limite": intentos.estado(request.remote_addr or "?"),
                }
            )

        @app.post("/api/login")
        def login():
            ip = request.remote_addr or "?"
            if intentos.bloqueado(ip):
                _registrar(f"login rechazado desde {ip}: bloqueada, faltan {intentos.espera(ip)} s")
                return jsonify({"error": "Demasiados intentos", "limite": intentos.estado(ip)}), 429
            datos = request.get_json(silent=True) or {}
            conn = abrir()
            try:
                fila = acceso.autenticar(
                    conn, str(datos.get("usuario", "")), str(datos.get("password", ""))
                )
            finally:
                conn.close()
            if fila is None:
                intentos.fallo(ip)
                _registrar(
                    f"login fallido desde {ip} (usuario {str(datos.get('usuario', ''))[:40]!r}); "
                    f"quedan {intentos.restantes(ip)} intentos"
                    + ("; IP bloqueada" if intentos.bloqueado(ip) else "")
                )
                return (
                    jsonify(
                        {"error": "Usuario o contraseña incorrectos", "limite": intentos.estado(ip)}
                    ),
                    401,
                )
            intentos.acierto(ip)
            _registrar(f"login correcto de {fila['usuario']!r} desde {ip}")
            session.clear()
            session.permanent = True
            session["usuario"] = fila["usuario"]
            session["v"] = acceso.huella(fila["hash"])
            return jsonify({"autenticado": True, "usuario": fila["usuario"]})

        @app.post("/api/logout")
        def logout():
            session.clear()
            return jsonify({"autenticado": False})

    @app.get("/")
    def pagina():
        return app.send_static_file("index.html")

    # PWA: el manifest y el service worker van en la raíz (el worker solo controla su carpeta).
    # Son públicos y no llevan datos; el worker no se cachea para que las actualizaciones lleguen.
    @app.get("/manifest.webmanifest")
    def manifest():
        resp = app.send_static_file("manifest.webmanifest")
        resp.mimetype = "application/manifest+json"
        return resp

    @app.get("/sw.js")
    def service_worker():
        resp = app.send_static_file("sw.js")
        resp.headers["Cache-Control"] = "no-cache"
        return resp

    def _fallo(mensaje: str, codigo: int):
        """Error de las herramientas, en JSON para que la página enseñe solo el mensaje."""
        return jsonify({"error": mensaje}), codigo

    espera_resumen: dict[str, float] = {}  # tipo -> cuándo se pidió por última vez (monotónico)

    @app.post("/api/herramientas/resumen/<tipo>")
    def enviar_resumen(tipo):
        """Envía por Telegram el resumen diario, semanal o mensual ahora, como haría el temporizador."""
        if tipo not in ("diario", "semanal", "mensual"):
            return _fallo("Resumen desconocido", 404)
        ahora = time.monotonic()
        if ahora - espera_resumen.get(tipo, -ESPERA_RESUMEN) < ESPERA_RESUMEN:
            return _fallo("Espera unos segundos antes de volver a enviarlo", 429)
        espera_resumen[tipo] = ahora
        conn = abrir()
        try:
            mensaje = resumen.texto(getattr(resumen, tipo)(conn, hoy()))
        except ValueError as e:
            return _fallo(str(e), 422)
        finally:
            conn.close()
        error = telegram.enviar(mensaje)
        if error:
            return _fallo(error, 502)
        return jsonify({"texto": mensaje})

    @app.post("/api/herramientas/copia")
    def copia_manual():
        """Sube ahora una copia a Dropbox, aunque no haya cambios."""
        if copia_ahora is None:
            return _fallo("Este servidor no hace copias a Dropbox", 503)
        try:
            res = copia_ahora()
        except (OSError, ValueError) as e:
            return _fallo(str(e), 502)
        return jsonify({"nombre": res["nombre"], "tamano": res["tamano"]})

    @app.get("/api/estado")
    def estado():
        return jsonify({"actualizado": actualizado(), "version": version.VERSION})

    @app.get("/api/opciones")
    def opciones():
        conn = abrir()
        try:
            grupos = [
                {"id": r["id"], "nombre": r["nombre"]}
                for r in conn.execute("SELECT id, nombre FROM grupos ORDER BY nombre")
            ]
            en_grupos: dict[int, list[int]] = {}
            for inst_id, g in conn.execute(
                "SELECT instrumento_id, grupo_id FROM compras UNION "
                "SELECT instrumento_id, grupo_id FROM ventas ORDER BY 1, 2"
            ):
                en_grupos.setdefault(inst_id, []).append(g)
            instr = [
                {
                    "id": r["id"],
                    "nombre": r["nombre"],
                    "tipo": r["tipo"],
                    "grupos": en_grupos[r["id"]],
                }
                for r in conn.execute("SELECT id, nombre, tipo FROM instrumentos ORDER BY nombre")
                if r["id"] in en_grupos
            ]
        finally:
            conn.close()
        return jsonify({"grupos": grupos, "instrumentos": instr, "periodos": periodos.PERIODOS})

    @app.get("/api/evolucion")
    def datos():
        periodo = request.args.get("periodo", "1M")
        try:
            periodos.inicio(periodo, hoy())  # solo para validar el nombre
        except ValueError as e:
            abort(400, str(e))
        intradia = periodo.upper() == periodos.INTRADIA
        conn = abrir()
        try:
            try:
                grupo, instrumento = _entero("grupo"), _entero("instrumento")
                divisa = evolucion.moneda(conn, grupo, instrumento)
                if intradia:
                    filas = evolucion.serie_intradia(conn, grupo, instrumento)
                    compras = []
                else:
                    filas = evolucion.serie(conn, grupo, instrumento)
                    compras = evolucion.aportaciones(conn, grupo, instrumento)
                # Los pasivos están en euros y no se atribuyen a un instrumento: solo se
                # restan cuando se mira una cartera o un grupo en euros.
                deuda = None
                if instrumento is None and divisa == "EUR":
                    pasivos.sincronizar_todos(conn, hoy())
                    deuda = pasivos.saldos(conn, grupo)
            except ValueError as e:  # p. ej. falta el tipo de cambio de una divisa
                abort(422, str(e))
        finally:
            conn.close()
        if intradia:
            r = periodos.recortar_dia(filas)
        else:
            r = periodos.recortar(filas, periodo, hoy(), compras)
        resumen = r["resumen"]
        # Con un instrumento concreto: su último precio (para compararlo con el banco).
        precio = None
        if instrumento is not None and r["hasta"]:
            conn = abrir()
            try:
                if intradia:  # el último tick (con su hora), no el cierre diario
                    f = conn.execute(
                        "SELECT p.momento, p.precio, i.divisa FROM precios_mercado p "
                        "JOIN instrumentos i ON i.id = p.instrumento_id "
                        "WHERE p.instrumento_id = ? AND p.momento <= ? "
                        "ORDER BY p.momento DESC LIMIT 1",
                        (instrumento, mercado.formatear(r["hasta"])),
                    ).fetchone()
                else:
                    f = conn.execute(
                        "SELECT p.fecha, p.precio, i.divisa FROM precios p "
                        "JOIN instrumentos i ON i.id = p.instrumento_id "
                        "WHERE p.instrumento_id = ? AND p.fecha <= ? ORDER BY p.fecha DESC LIMIT 1",
                        (instrumento, r["hasta"].isoformat()),
                    ).fetchone()
                # Participaciones que había al final del periodo (solo con un instrumento concreto:
                # sumar las de instrumentos distintos no significaría nada).
                limite = r["hasta"].date() if isinstance(r["hasta"], datetime) else r["hasta"]
                try:
                    pasos = posicion.historial(conn, instrumento, grupo)
                except ValueError:  # datos incoherentes: sin participaciones, el resto sigue
                    pasos = None
                part = None
                if pasos is not None:
                    part = next((p for fecha, p, _ in reversed(pasos) if fecha <= limite.isoformat()), 0)
            finally:
                conn.close()
            if f:
                precio = {"fecha": f[0], "valor": float(f[1]), "divisa": f[2], "participaciones": _num(part)}
        deudas = []
        for p in r["puntos"]:
            dia = p["fecha"].date() if isinstance(p["fecha"], datetime) else p["fecha"]
            deudas.append(deuda(dia) if deuda else None)
        hay_deuda = any(d for d in deudas)
        return jsonify(
            {
                "precio": precio,
                "hay_deuda": hay_deuda,
                "periodo": periodo.upper(),
                "divisa": divisa,
                "desde": r["desde"] and r["desde"].isoformat(),
                "hasta": r["hasta"] and r["hasta"].isoformat(),
                "resumen": resumen and {k: _num(v) for k, v in resumen.items()},
                "puntos": [
                    {
                        "fecha": p["fecha"].isoformat(),
                        "valor": _num(p["valor"]),
                        "invertido": _num(p["invertido"]),
                        "ganancia": _num(p["ganancia"]),
                        "rentabilidad": _num(p["rentabilidad"]),
                        "deuda": _num(d) if hay_deuda else None,
                        "neto": _num(p["valor"] - d) if hay_deuda else None,
                    }
                    for p, d in zip(r["puntos"], deudas)
                ],
                "aportaciones": [
                    {
                        "fecha": a["fecha"].isoformat(),
                        "importe": _num(a["importe"]),
                        "instrumentos": a["instrumentos"],
                    }
                    for a in r["aportaciones"]
                ],
            }
        )

    def _json_fila(valor):
        if isinstance(valor, date):
            return valor.isoformat()
        return _num(valor) if hasattr(valor, "as_tuple") or valor is None else valor

    def _filas_analisis(filas):
        return [{k: _json_fila(v) for k, v in f.items()} for f in filas]

    @app.get("/api/analisis")
    def datos_analisis():
        granularidad = request.args.get("granularidad", "mes")
        if granularidad not in analisis.GRANULARIDADES:
            abort(400, f"granularidad desconocida: {granularidad!r}")
        grupo, instrumento = _entero("grupo"), _entero("instrumento")
        tipo = request.args.get("tipo") or None
        if tipo is not None and tipo not in instrumentos.TIPOS:
            abort(400, f"tipo desconocido: {tipo!r}")
        conn = abrir()
        try:
            try:
                r = analisis.periodos(conn, granularidad, grupo, instrumento, tipo, hoy())
                if instrumento is None and request.args.get("hijos") == "1":
                    h = analisis.hijos(conn, granularidad, grupo, tipo, hoy())
                else:
                    h = {"nivel": None, "hijos": []}
                f = analisis.flujo(conn, granularidad, grupo, instrumento, tipo, hoy())
            except ValueError as e:  # p. ej. falta el tipo de cambio de una divisa
                abort(422, str(e))
        finally:
            conn.close()
        return jsonify(
            {
                "granularidad": granularidad,
                "divisa": r["moneda"],
                "filas": _filas_analisis(r["filas"]),
                "flujo": _filas_analisis(f),
                "nivel_hijos": h["nivel"],
                "hijos": [
                    {
                        "id": x["id"],
                        "nombre": x["nombre"],
                        "divisa": x["moneda"],
                        "filas": _filas_analisis(x["filas"]),
                    }
                    for x in h["hijos"]
                ],
            }
        )

    @app.get("/api/analisis/desglose")
    def desglose_analisis():
        periodo = request.args.get("periodo", "")
        grupo, instrumento = _entero("grupo"), _entero("instrumento")
        tipo = request.args.get("tipo") or None
        if tipo is not None and tipo not in instrumentos.TIPOS:
            abort(400, f"tipo desconocido: {tipo!r}")
        conn = abrir()
        try:
            try:
                r = analisis.desglose(conn, periodo, grupo, instrumento, tipo, hoy())
            except ValueError as e:
                abort(400 if "periodo" in str(e) else 422, str(e))
        finally:
            conn.close()
        return jsonify(
            {"periodo": r["periodo"], "divisa": r["moneda"], "filas": _filas_analisis(r["filas"])}
        )

    @app.get("/api/operaciones")
    def operaciones():
        conn = abrir()
        try:
            info = {r["id"]: r for r in conn.execute("SELECT id, divisa, tipo FROM instrumentos")}
            arbol = {r["id"]: {"id": r["id"], "nombre": r["nombre"], "instrumentos": {}}
                     for r in conn.execute("SELECT id, nombre FROM grupos ORDER BY nombre")}
            for tipo, filas in (("compra", compras.listar(conn)), ("venta", ventas.listar(conn))):
                for o in filas:
                    instr = arbol[o["grupo_id"]]["instrumentos"].setdefault(
                        o["instrumento_id"],
                        {"id": o["instrumento_id"], "nombre": o["instrumento"],
                         "divisa": info[o["instrumento_id"]]["divisa"],
                         "tipo": info[o["instrumento_id"]]["tipo"], "operaciones": []},
                    )
                    instr["operaciones"].append(
                        {
                            "tipo": tipo,
                            "id": o["id"],
                            "fecha": o["fecha"].isoformat(),
                            "participaciones": _num(o["participaciones"]),
                            "precio": _num(o["precio"]),
                            "comision": _num(o["comision"]),
                            # compra: lo aportado (con comisión); venta: lo cobrado (menos comisión)
                            "importe": _num(
                                o["participaciones"] * o["precio"]
                                + (o["comision"] if tipo == "compra" else -o["comision"])
                            ),
                        }
                    )
            # Participaciones que quedan de cada instrumento en cada grupo (texto, exacto): el botón
            # "Vender todo" las rellena sin perder decimales.
            for g in arbol.values():
                for x in g["instrumentos"].values():
                    try:
                        pos = posicion.calcular(conn, x["id"], g["id"])["participaciones"]
                        x["participaciones_actuales"] = format(pos.normalize(), "f")
                    except ValueError:  # datos incoherentes: sin botón, el resto sigue
                        x["participaciones_actuales"] = None
        finally:
            conn.close()
        grupos_ = []
        for g in arbol.values():
            instrumentos = sorted(g["instrumentos"].values(), key=lambda x: x["nombre"].lower())
            for x in instrumentos:  # más recientes primero
                x["operaciones"].sort(key=lambda o: (o["fecha"], o["id"]), reverse=True)
            grupos_.append({"id": g["id"], "nombre": g["nombre"], "instrumentos": instrumentos})
        return jsonify({"grupos": grupos_})

    @app.post("/api/operaciones")
    def crear_operacion():
        """JSON: tipo (compra|venta), instrumento, grupo, fecha (AAAA-MM-DD), participaciones,
        precio, comision (opcional). Los números van como texto para no perder precisión."""
        d = request.get_json(silent=True) or {}
        modulo = {"compra": compras, "venta": ventas}.get(d.get("tipo"))
        if modulo is None:
            abort(400, "tipo debe ser 'compra' o 'venta'")
        try:
            fecha = date.fromisoformat(str(d.get("fecha")))
            instrumento, grupo = int(d.get("instrumento")), int(d.get("grupo"))
        except (ValueError, TypeError):
            abort(400, "fecha, instrumento o grupo no válidos")
        conn = abrir()
        try:
            try:
                id_ = modulo.anadir(
                    conn, instrumento, fecha, d.get("participaciones"), d.get("precio"),
                    d.get("comision") or 0, grupo_id=grupo,
                )
            except (ValueError, TypeError) as e:
                abort(422, str(e))
            except sqlite3.IntegrityError:
                abort(422, "El instrumento o el grupo no existen")
        finally:
            conn.close()
        tras_operacion()
        return jsonify({"id": id_}), 201

    @app.put("/api/operaciones/<tipo>/<int:op_id>")
    def editar_operacion(tipo, op_id):
        """JSON: fecha, participaciones, precio, comision. El instrumento y el grupo no cambian."""
        modulo = {"compra": compras, "venta": ventas}.get(tipo)
        if modulo is None:
            abort(404, "tipo desconocido")
        d = request.get_json(silent=True) or {}
        try:
            fecha = date.fromisoformat(str(d.get("fecha")))
        except ValueError:
            abort(400, "fecha no válida")
        conn = abrir()
        try:
            try:
                existia = modulo.editar(
                    conn, op_id, fecha, d.get("participaciones"), d.get("precio"),
                    d.get("comision") or 0,
                )
            except (ValueError, TypeError) as e:  # datos no válidos o ventas que quedarían sin cubrir
                abort(422, str(e))
        finally:
            conn.close()
        if not existia:
            abort(404, "No existe esa operación")
        tras_operacion()
        return "", 204

    @app.delete("/api/operaciones/<tipo>/<int:op_id>")
    def borrar_operacion(tipo, op_id):
        modulo = {"compra": compras, "venta": ventas}.get(tipo)
        if modulo is None:
            abort(404, "tipo desconocido")
        conn = abrir()
        try:
            try:
                existia = modulo.borrar(conn, op_id)
            except ValueError as e:  # borrar la compra dejaría ventas sin cubrir
                abort(422, str(e))
        finally:
            conn.close()
        if not existia:
            abort(404, "No existe esa operación")
        tras_operacion()
        return "", 204

    def _csv_subido():
        """El fichero CSV subido en el formulario (400 si no viene)."""
        archivo = request.files.get("archivo")
        if archivo is None or not archivo.filename:
            abort(400, "falta el fichero CSV")
        return archivo

    @app.post("/api/importar/vista-previa")
    def importar_vista_previa():
        archivo, grupo = _csv_subido(), request.form.get("grupo", "")
        conn = abrir()
        try:
            with tempfile.TemporaryDirectory() as carpeta:
                ruta = Path(carpeta) / "ordenes.csv"
                archivo.save(ruta)
                try:
                    if importacion_propia.es_formato_propio(ruta):
                        plan = importacion_propia.preparar(conn, ruta, grupo)
                        return jsonify(importacion_propia.a_json(plan))
                    if importacion_ibkr.es_flex_query(ruta):
                        plan = importacion_ibkr.preparar(conn, ruta, grupo)
                        return jsonify(importacion_ibkr.a_json(plan))
                    if importacion_bitvavo.es_bitvavo(ruta):
                        plan = importacion_bitvavo.preparar(conn, ruta, grupo)
                        return jsonify(importacion_bitvavo.a_json(plan))
                    p = importacion.previsualizar(conn, ruta, grupo)
                except (ValueError, UnicodeDecodeError) as e:
                    abort(422, str(e))
        finally:
            conn.close()
        return jsonify(
            {
                "isin": p["isin"],
                "divisa": p["divisa"],
                "existente": p["existente"],
                "ya_importado": p["ya_importado"],
                "ignoradas": p["ignoradas"],
                "invertido": _num(p["invertido"]),
                "compras": [
                    {"fecha": f.isoformat(), "participaciones": _num(n), "precio": _num(pr)}
                    for f, n, pr in p["compras"]
                ],
            }
        )

    @app.post("/api/importar")
    def importar_csv():
        archivo, grupo = _csv_subido(), request.form.get("grupo", "")
        nombre = request.form.get("nombre", "")
        conn = abrir()
        try:
            with tempfile.TemporaryDirectory() as carpeta:
                ruta = Path(carpeta) / "ordenes.csv"
                archivo.save(ruta)
                try:
                    if importacion_propia.es_formato_propio(ruta):  # CSV exportado por la app
                        plan = importacion_propia.preparar(conn, ruta, grupo)
                        importacion_propia.aplicar(conn, plan)
                        resumen = importacion_propia.resumen(plan)
                    elif importacion_ibkr.es_flex_query(ruta):  # acciones de Interactive Brokers
                        plan = importacion_ibkr.preparar(conn, ruta, grupo)
                        importacion_ibkr.aplicar(conn, plan)
                        resumen = importacion_ibkr.resumen(plan)
                    elif importacion_bitvavo.es_bitvavo(ruta):  # bitcoin de Bitvavo
                        plan = importacion_bitvavo.preparar(conn, ruta, grupo)
                        importacion_bitvavo.aplicar(conn, plan)
                        resumen = importacion_bitvavo.resumen(plan)
                    else:
                        p = importacion.previsualizar(conn, ruta, grupo)  # ISIN y divisa, del fichero
                        plan = importacion.importar(
                            conn, ruta, p["isin"], p["existente"] or nombre, p["divisa"],
                            request.form.get("ticker_yahoo"), grupo,
                        )
                        resumen = importacion.resumen(plan)
                except (ValueError, UnicodeDecodeError) as e:  # incluye FondoYaImportado
                    abort(422, str(e))
        finally:
            conn.close()
        tras_importar()  # sin precios no se puede dibujar nada: se bajan ya
        return jsonify({"resumen": resumen}), 201

    @app.get("/api/instrumentos/<int:instrumento_id>/exportar")
    def exportar_instrumento(instrumento_id):
        """?grupo=<id>: descarga el CSV con las operaciones del instrumento en ese grupo."""
        grupo_id = _entero("grupo")
        if grupo_id is None:
            abort(400, "falta el grupo")
        conn = abrir()
        try:
            texto = exportacion.exportar(conn, instrumento_id, grupo_id)
            inst = instrumentos.obtener(conn, instrumento_id)
            g = conn.execute("SELECT nombre FROM grupos WHERE id = ?", (grupo_id,)).fetchone()
        finally:
            conn.close()
        if texto is None or g is None:
            abort(404, "No hay operaciones de ese instrumento en ese grupo")
        return send_file(
            io.BytesIO(texto.encode("utf-8-sig")),
            mimetype="text/csv",
            as_attachment=True,
            download_name=exportacion.nombre_fichero(inst["nombre"], g["nombre"]),
        )

    @app.get("/api/grupos/<int:grupo_id>/exportar")
    def exportar_tipo(grupo_id):
        """?tipo=Accion (por defecto): un CSV con todos los instrumentos de ese tipo en el grupo."""
        tipo = instrumentos.normalizar_tipo(request.args.get("tipo", "Accion"))
        if tipo not in instrumentos.TIPOS:
            abort(400, "tipo de instrumento no válido")
        conn = abrir()
        try:
            texto = exportacion.exportar_tipo(conn, grupo_id, tipo)
            g = conn.execute("SELECT nombre FROM grupos WHERE id = ?", (grupo_id,)).fetchone()
        finally:
            conn.close()
        if texto is None or g is None:
            abort(404, "Ese grupo no tiene operaciones de ese tipo")
        return send_file(
            io.BytesIO(texto.encode("utf-8-sig")),
            mimetype="text/csv",
            as_attachment=True,
            download_name=exportacion.nombre_fichero(exportacion.NOMBRE_TIPO[tipo], g["nombre"]),
        )

    @app.post("/api/grupos")
    def crear_grupo():
        d = request.get_json(silent=True) or {}
        conn = abrir()
        try:
            try:
                id_ = grupos_.anadir(conn, str(d.get("nombre") or ""))
            except ValueError as e:  # nombre vacío o repetido
                abort(422, str(e))
        finally:
            conn.close()
        return jsonify({"id": id_}), 201

    @app.delete("/api/grupos/<int:grupo_id>")
    def borrar_grupo(grupo_id):
        conn = abrir()
        try:
            try:
                if request.args.get("con_operaciones") == "1":
                    existia = grupos_.borrar_con_operaciones(conn, grupo_id)
                else:
                    existia = grupos_.borrar(conn, grupo_id)
            except ValueError as e:  # todavía tiene compras o ventas
                abort(422, str(e))
        finally:
            conn.close()
        if not existia:
            abort(404, "No existe ese grupo")
        return "", 204

    @app.post("/api/instrumentos")
    def crear_instrumento():
        """JSON: nombre, tipo (Fondo|ETF|Accion|Cripto|Plan_pensiones), divisa, identificador
        (ISIN, ticker o código DGS según el tipo), ticker_yahoo (opcional). Si ya hay un
        instrumento con ese identificador se reutiliza (y se le pone el ticker de Yahoo, si se
        da). Responde 201 si lo crea y 200 si reutiliza uno."""
        d = request.get_json(silent=True) or {}
        nombre = str(d.get("nombre") or "").strip()
        ident = str(d.get("identificador") or "").strip().upper()
        ticker = str(d.get("ticker_yahoo") or "").strip().upper() or None
        conn = abrir()
        try:
            existente = next((i for i in instrumentos.listar(conn) if ident and i["identificador"] == ident), None)
            try:
                if existente:
                    if ticker:
                        instrumentos.asignar_ticker_yahoo(conn, existente["id"], ticker)
                    inst, creado = existente, False
                else:
                    if not nombre:
                        raise ValueError("Falta el nombre")
                    id_ = instrumentos.anadir(
                        conn, nombre, str(d.get("tipo") or ""), str(d.get("divisa") or "").strip().upper(),
                        ident, ticker,
                    )
                    inst, creado = instrumentos.obtener(conn, id_), True
            except sqlite3.IntegrityError:  # tipo o divisa que la base no admite
                abort(422, "Tipo o divisa no válidos")
            except ValueError as e:  # falta el identificador o el nombre, o ya existe
                abort(422, str(e))
            resp = {"id": inst["id"], "nombre": inst["nombre"], "divisa": inst["divisa"],
                    "tipo": inst["tipo"], "creado": creado}
        finally:
            conn.close()
        return jsonify(resp), 201 if creado else 200

    @app.get("/api/instrumentos/<int:instrumento_id>")
    def datos_instrumento(instrumento_id):
        conn = abrir()
        try:
            inst = instrumentos.obtener(conn, instrumento_id)
        finally:
            conn.close()
        if inst is None:
            abort(404, "No existe ese instrumento")
        return jsonify({"id": inst["id"], "nombre": inst["nombre"], "tipo": inst["tipo"],
                        "divisa": inst["divisa"], "identificador": inst["identificador"] or "",
                        "ticker_yahoo": inst["ticker_yahoo"] or ""})

    @app.put("/api/instrumentos/<int:instrumento_id>")
    def editar_instrumento(instrumento_id):
        """JSON: nombre, identificador, ticker_yahoo (los que falten no se tocan; ticker vacío
        lo quita). El tipo y la divisa no se cambian."""
        d = request.get_json(silent=True) or {}
        conn = abrir()
        try:
            try:
                if instrumentos.obtener(conn, instrumento_id) is None:
                    abort(404, "No existe ese instrumento")
                if "nombre" in d:
                    instrumentos.renombrar(conn, instrumento_id, str(d["nombre"] or ""))
                if str(d.get("identificador") or "").strip():
                    instrumentos.asignar_identificador(conn, instrumento_id, str(d["identificador"]))
                if "ticker_yahoo" in d:
                    instrumentos.asignar_ticker_yahoo(conn, instrumento_id, d["ticker_yahoo"])
            except ValueError as e:
                abort(422, str(e))
        finally:
            conn.close()
        return "", 204

    @app.delete("/api/instrumentos/<int:instrumento_id>")
    def borrar_instrumento(instrumento_id):
        conn = abrir()
        try:
            existia = instrumentos.borrar_con_operaciones(conn, instrumento_id)
        finally:
            conn.close()
        if not existia:
            abort(404, "No existe ese instrumento")
        return "", 204

    @app.post("/api/instrumentos/<int:instrumento_id>/mover")
    def mover_instrumento(instrumento_id):
        d = request.get_json(silent=True) or {}
        try:
            origen, destino = int(d["origen"]), int(d["destino"])
        except (KeyError, TypeError, ValueError):
            abort(400, "faltan los grupos de origen y destino")
        conn = abrir()
        try:
            try:
                movidas = grupos_.mover_instrumento(conn, instrumento_id, origen, destino)
            except ValueError as e:  # mismo grupo, destino inexistente o nada que mover
                abort(422, str(e))
        finally:
            conn.close()
        return jsonify({"movidas": movidas})

    @app.get("/api/aportacion/<int:compra_id>")
    def datos_aportacion(compra_id):
        conn = abrir()
        try:
            a = aportacion.serie(conn, compra_id)
        finally:
            conn.close()
        if a is None:
            abort(404, "No existe esa compra")
        ultimo = a["puntos"][-1]
        return jsonify(
            {
                "instrumento": a["instrumento"],
                "grupo": a["grupo"],
                "divisa": a["divisa"],
                "fecha": a["fecha"].isoformat(),
                "participaciones": _num(a["participaciones"]),
                "precio": _num(a["precio"]),
                "comision": _num(a["comision"]),
                "aportado": _num(a["aportado"]),
                "resumen": {k: _num(ultimo[k]) for k in ("valor", "ganancia", "rentabilidad")},
                "hermanas": [
                    {"id": h["id"], "fecha": h["fecha"].isoformat(), "importe": _num(h["importe"])}
                    for h in a["hermanas"]
                ],
                "puntos": [
                    {k: p[k].isoformat() if k == "fecha" else _num(p[k]) for k in p}
                    for p in a["puntos"]
                ],
            }
        )


    def _fecha(valor, campo="fecha"):
        try:
            return date.fromisoformat(str(valor))
        except ValueError:
            abort(400, f"{campo} no válida")

    def _cambiar_pasivo(accion):
        """Abre la base, ejecuta `accion(conn)` y traduce los errores de validación a 422."""
        conn = abrir()
        try:
            try:
                resultado = accion(conn)
            except (ValueError, TypeError) as e:
                abort(422, str(e))
        finally:
            conn.close()
        tras_operacion()
        return resultado

    @app.get("/api/pasivos")
    def listar_pasivos():
        conn = abrir()
        try:
            lista = pasivos.listar(conn, hoy())
            grupos = [
                {"id": r["id"], "nombre": r["nombre"]}
                for r in conn.execute("SELECT id, nombre FROM grupos ORDER BY nombre")
            ]
            ingresos = pasivos.ingresos_mensuales(conn)
            # Valor actual de las carteras en euros (para deuda/activos): "todos" y por grupo.
            # None si no se puede calcular (sin datos, divisa distinta del euro o falta un cambio).
            activos = {}
            for clave, g in [("todos", None)] + [(str(x["id"]), x["id"]) for x in grupos]:
                try:
                    if evolucion.moneda(conn, g, None) != "EUR":
                        activos[clave] = None
                        continue
                    filas = evolucion.serie(conn, g, None)
                    activos[clave] = filas[-1]["valor"] if filas else None
                except ValueError:
                    activos[clave] = None
        finally:
            conn.close()

        def iso(x):
            return x.isoformat() if isinstance(x, date) else _num(x) if hasattr(x, "as_tuple") else x

        def limpio(v):
            if isinstance(v, list):
                return [limpio(i) for i in v]
            if isinstance(v, dict):
                return {k: limpio(i) for k, i in v.items()}
            return iso(v)

        return jsonify({
            "grupos": grupos,
            "pasivos": limpio(lista),
            "activos": limpio(activos),
            "ingresos_mensuales": limpio(ingresos),
        })

    @app.put("/api/pasivos/ingresos")
    def fijar_ingresos():
        d = request.get_json(silent=True) or {}
        _cambiar_pasivo(lambda conn: pasivos.fijar_ingresos(conn, d.get("importe")))
        return "", 204

    def _csv_respuesta(texto, nombre):
        return send_file(
            io.BytesIO(texto.encode("utf-8-sig")),
            mimetype="text/csv",
            as_attachment=True,
            download_name=nombre,
        )

    @app.get("/api/pasivos/exportar")
    def exportar_pasivos():
        """?grupo=<id> (opcional): CSV con un pasivo por fila."""
        grupo_id = _entero("grupo")
        conn = abrir()
        try:
            lista = pasivos.listar(conn, hoy())
        finally:
            conn.close()
        texto = pasivos_exportacion.resumen(lista, grupo_id)
        if texto is None:
            abort(404, "No hay pasivos que exportar")
        return _csv_respuesta(texto, "Pasivos.csv")

    @app.get("/api/pasivos/<int:pasivo_id>/exportar")
    def exportar_cuadro_pasivo(pasivo_id):
        """CSV con el cuadro de amortización de un préstamo (el mismo de la pestaña)."""
        conn = abrir()
        try:
            try:
                c = pasivos.cuadro(conn, pasivo_id, hoy())
            except ValueError as e:
                abort(404 if "No existe" in str(e) else 422, str(e))
        finally:
            conn.close()
        return _csv_respuesta(
            pasivos_exportacion.cuadro(c), pasivos_exportacion.nombre_fichero(c["nombre"], "Amortización - ")
        )

    @app.get("/api/pasivos/<int:pasivo_id>/cuadro")
    def cuadro_pasivo(pasivo_id):
        conn = abrir()
        try:
            try:
                c = pasivos.cuadro(conn, pasivo_id, hoy())
            except ValueError as e:
                abort(404 if "No existe" in str(e) else 422, str(e))
        finally:
            conn.close()
        for f in c["filas"]:
            f["fecha"] = f["fecha"].isoformat()
            for k in ("cuota", "capital", "intereses", "saldo"):
                f[k] = _num(f[k])
        for k in ("importe", "porcentaje", "total_capital", "total_intereses"):
            c[k] = _num(c[k])
        return jsonify(c)

    @app.post("/api/pasivos")
    def crear_pasivo():
        d = request.get_json(silent=True) or {}
        fecha = _fecha(d.get("fecha_inicio"), "fecha_inicio")
        try:
            grupo = int(d.get("grupo"))
        except (ValueError, TypeError):
            abort(400, "grupo no válido")
        if d.get("tipo") == "Prestamo":
            def accion(conn):
                return pasivos.anadir_prestamo(
                    conn, d.get("nombre"), grupo, str(d.get("importe", "")), fecha,
                    str(d.get("interes", "")), str(d.get("anios", "")),
                    variable=bool(d.get("variable")), hoy=hoy(),
                    porcentaje=str(d.get("porcentaje", "")),
                )
        elif d.get("tipo") == "Pignoracion":
            def accion(conn):
                return pasivos.anadir_pignoracion(
                    conn, d.get("nombre"), grupo, str(d.get("importe", "")), fecha
                )
        else:
            abort(400, "tipo debe ser 'Prestamo' o 'Pignoracion'")
        return jsonify({"id": _cambiar_pasivo(accion)}), 201

    @app.put("/api/pasivos/<int:pasivo_id>")
    def editar_pasivo(pasivo_id):
        d = request.get_json(silent=True) or {}
        fecha = _fecha(d.get("fecha_inicio"), "fecha_inicio")
        try:
            grupo = int(d.get("grupo"))
        except (ValueError, TypeError):
            abort(400, "grupo no válido")
        _cambiar_pasivo(
            lambda conn: pasivos.editar(
                conn, pasivo_id, d.get("nombre"), grupo, str(d.get("importe", "")), fecha, hoy(),
                interes=str(d.get("interes", "")), anios=str(d.get("anios", "")),
                variable=bool(d.get("variable")), porcentaje=str(d.get("porcentaje", "")),
            )
        )
        return "", 204

    @app.delete("/api/pasivos/<int:pasivo_id>")
    def borrar_pasivo(pasivo_id):
        if not _cambiar_pasivo(lambda conn: pasivos.borrar(conn, pasivo_id)):
            abort(404, "No existe ese pasivo")
        return "", 204

    @app.post("/api/pasivos/<int:pasivo_id>/extraordinaria")
    def amortizar_pasivo(pasivo_id):
        d = request.get_json(silent=True) or {}
        fecha = _fecha(d.get("fecha"))
        id_ = _cambiar_pasivo(
            lambda conn: pasivos.amortizar(
                conn, pasivo_id, fecha, str(d.get("importe", "")), d.get("modo"), hoy()
            )
        )
        return jsonify({"id": id_}), 201

    @app.put("/api/pasivos/<int:pasivo_id>/movimientos/<int:mov_id>")
    def editar_movimiento_pasivo(pasivo_id, mov_id):
        d = request.get_json(silent=True) or {}
        fecha = _fecha(d.get("fecha"))
        _cambiar_pasivo(
            lambda conn: pasivos.editar_amortizacion(
                conn, pasivo_id, mov_id, fecha, str(d.get("importe", "")), d.get("modo"), hoy()
            )
        )
        return "", 204

    @app.delete("/api/pasivos/<int:pasivo_id>/movimientos/<int:mov_id>")
    def borrar_movimiento_pasivo(pasivo_id, mov_id):
        if not _cambiar_pasivo(
            lambda conn: pasivos.borrar_amortizacion(conn, pasivo_id, mov_id, hoy())
        ):
            abort(404, "No existe esa amortización")
        return "", 204

    @app.post("/api/pasivos/<int:pasivo_id>/interes")
    def cambiar_interes_pasivo(pasivo_id):
        d = request.get_json(silent=True) or {}
        desde = _fecha(d.get("desde"), "desde")
        _cambiar_pasivo(
            lambda conn: pasivos.cambiar_interes(conn, pasivo_id, desde, str(d.get("interes", "")), hoy())
        )
        return "", 204

    @app.delete("/api/pasivos/<int:pasivo_id>/interes/<desde>")
    def borrar_interes_pasivo(pasivo_id, desde):
        fecha = _fecha(desde, "desde")
        if not _cambiar_pasivo(
            lambda conn: pasivos.borrar_cambio_interes(conn, pasivo_id, fecha, hoy())
        ):
            abort(404, "No existe ese cambio de interés")
        return "", 204

    @app.post("/api/pasivos/<int:pasivo_id>/cerrar")
    def cerrar_pasivo(pasivo_id):
        d = request.get_json(silent=True) or {}
        fecha = _fecha(d["fecha"]) if d.get("fecha") else hoy()
        _cambiar_pasivo(lambda conn: pasivos.cerrar(conn, pasivo_id, fecha, hoy()))
        return "", 204

    @app.post("/api/pasivos/<int:pasivo_id>/reabrir")
    def reabrir_pasivo(pasivo_id):
        _cambiar_pasivo(lambda conn: pasivos.reabrir(conn, pasivo_id, hoy()))
        return "", 204

    return app
