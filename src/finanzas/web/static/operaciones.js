"use strict";
// Pestaña Operaciones: navegación Grupos > Tipo de instrumento > Instrumentos > Operaciones con los datos reales
// (GET /api/operaciones). Añadir, editar y borrar operaciones guardan de verdad (POST/PUT/DELETE);
// importar CSV, mover un instrumento de grupo y crear un instrumento también guardan.
(() => {
  const $ = (id) => document.getElementById(id);

  let DATOS = []; // grupos > instrumentos > ops, ya con los textos listos para pintar
  const fechaOp = new Intl.DateTimeFormat("es-ES", { day: "2-digit", month: "short", year: "numeric" });
  let RAW = null; // última respuesta de /api/operaciones, para repintar al cambiar el modo privado
  const numeroReal = new Intl.NumberFormat("es-ES", { maximumFractionDigits: 6 });
  const numero = ocultable(numeroReal); // participaciones: se ocultan en modo privado
  // Precio (se ve siempre) e importe (se oculta en modo privado)
  const dinero = (n, divisa) => {
    try {
      return new Intl.NumberFormat("es-ES", { style: "currency", currency: divisa, maximumFractionDigits: 2 }).format(n);
    } catch (e) {
      return `${numeroReal.format(n)} ${divisa}`;
    }
  };
  const importe = (n, divisa) => (estado.privado ? OCULTO : dinero(n, divisa));

  // Tipos de instrumento, en el orden en que se muestran (clave de la base de datos → nombre)
  const TIPOS = [
    ["Fondo", "Fondos"],
    ["ETF", "ETFs"],
    ["Accion", "Acciones"],
    ["Cripto", "Cripto"],
    ["Plan_pensiones", "Planes de pensiones"],
  ];
  const nombreTipo = (clave) => (TIPOS.find(([c]) => c === clave) || [clave, clave])[1];
  // "4 fondos", "1 acción": cuenta con el nombre del tipo en singular o plural
  const SINGULAR = { Fondo: "fondo", ETF: "ETF", Accion: "acción", Cripto: "cripto", Plan_pensiones: "plan de pensiones" };
  const PLURAL = { Fondo: "fondos", ETF: "ETFs", Accion: "acciones", Cripto: "cripto", Plan_pensiones: "planes de pensiones" };

  // Instrumentos creados desde esta pantalla en cada grupo, [{grupo, inst}]. El servidor solo
  // coloca un instrumento en un grupo cuando tiene operaciones en él: hasta la primera compra
  // se mantiene aquí para poder abrirlo y añadirla (si recargas la página, desaparece del grupo).
  const creados = [];

  // De la respuesta del servidor a lo que pinta la lista: [tipo, fecha, participaciones, importe, id, detalle]
  function preparaDatos(r) {
    return r.grupos.map((g) => {
      const instrumentos = g.instrumentos.map((x) => ({
        id: x.id,
        nombre: x.nombre,
        divisa: x.divisa,
        tipo: x.tipo,
        posicion: x.participaciones_actuales, // texto exacto, para "Vender todo"
        ops: x.operaciones.map((o) => [
          o.tipo,
          fechaOp.format(new Date(o.fecha + "T00:00:00")).replace(/\./g, ""),
          numero.format(o.participaciones),
          importe(o.importe, x.divisa),
          o.id,
          `${numero.format(o.participaciones)} part. a ${dinero(o.precio, x.divisa)}` +
            (o.comision ? ` · comisión ${importe(o.comision, x.divisa)}` : ""),
          o, // datos tal cual, para rellenar el diálogo de editar
        ]),
      }));
      for (const c of creados) {
        if (c.grupo === g.id && !instrumentos.some((x) => x.id === c.inst.id)) instrumentos.push({ ...c.inst, ops: [] });
      }
      instrumentos.sort((a, b) => a.nombre.toLowerCase().localeCompare(b.nombre.toLowerCase()));
      return { id: g.id, nombre: g.nombre, instrumentos };
    });
  }

  async function enviar(url, opciones) {
    const r = await fetch(url, opciones);
    if (!r.ok) {
      // el servidor responde con una página HTML de error: se enseña solo el mensaje
      const html = new DOMParser().parseFromString(await r.text(), "text/html");
      throw new Error(html.querySelector("p")?.textContent.trim() || r.statusText);
    }
  }
  async function recargar() {
    RAW = await pedir("/api/operaciones");
    DATOS = preparaDatos(RAW);
    if (nav.g !== null && !DATOS[nav.g]) nav.g = nav.t = nav.i = null;
    else if (nav.i !== null && !DATOS[nav.g].instrumentos[nav.i]) nav.i = null;
    if (nav.t !== null && nav.i === null && !tiposDelGrupo().some(([c]) => c === nav.t)) nav.t = null;
    pintar();
    if (typeof refrescarGrafico === "function") await refrescarGrafico();
  }
  function error(id, texto) {
    $(id).textContent = texto || "";
    $(id).hidden = !texto;
  }

  // Grupo (índice), tipo de instrumento (clave) e instrumento (índice en el grupo) abiertos;
  // null = ese nivel no está abierto
  const nav = { g: null, t: null, i: null };
  const grupo = () => DATOS[nav.g];
  const instrumento = () => DATOS[nav.g].instrumentos[nav.i];
  // Tipos que tiene el grupo abierto, [clave, nombre, nº de instrumentos], en el orden de TIPOS
  const tiposDelGrupo = () => {
    const claves = new Set(grupo().instrumentos.map((x) => x.tipo));
    const conocidos = TIPOS.map(([c]) => c);
    return [...conocidos, ...[...claves].filter((c) => !conocidos.includes(c))]
      .filter((c) => claves.has(c))
      .map((c) => [c, nombreTipo(c), grupo().instrumentos.filter((x) => x.tipo === c).length]);
  };
  const plural = (n, uno, varios) => `${n} ${n === 1 ? uno : varios}`;

  function boton(texto, extra = {}, clase = "") {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = texto;
    if (clase) b.className = clase;
    Object.assign(b.dataset, extra);
    return b;
  }

  // Fila navegable (grupo o instrumento): título, subtítulo y flecha
  function fila(titulo, detalle, alPulsar) {
    const li = document.createElement("li");
    const b = document.createElement("button");
    b.type = "button";
    b.className = "tarjeta-nav";
    const t = document.createElement("strong");
    t.textContent = titulo;
    const d = document.createElement("span");
    d.className = "op-detalle";
    d.textContent = detalle;
    const flecha = document.createElement("span");
    flecha.className = "flecha";
    flecha.textContent = "›";
    const cuerpo = document.createElement("span");
    cuerpo.className = "op-cuerpo";
    cuerpo.append(t, d);
    b.append(cuerpo, flecha);
    b.addEventListener("click", alPulsar);
    li.append(b);
    return li;
  }

  function filaOperacion([tipo, fecha, part, importe, id, detalle, datos]) {
    const li = document.createElement("li");
    li.className = "op";
    li.dataset.tipo = tipo;
    li.dataset.id = id;
    li.innerHTML =
      '<label class="check"><input type="checkbox" aria-label="Seleccionar"></label>' +
      '<div class="op-cuerpo"><div class="op-linea"><strong></strong><span class="op-importe"></span></div>' +
      '<div class="op-detalle"></div></div>';
    li.querySelector("strong").textContent = `${tipo === "compra" ? "Compra" : "Venta"} · ${fecha}`;
    li.querySelector(".op-importe").textContent = importe;
    li.querySelector(".op-detalle").textContent = detalle;
    const e = boton("", { editar: `${tipo}:${id}` }, "icono");
    e.setAttribute("aria-label", "Editar esta operación");
    e.title = "Editar";
    e.innerHTML = '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/></svg>';
    li.append(e);
    if (tipo === "compra" && id) {
      const g = boton("", { aportacion: id }, "icono");
      g.setAttribute("aria-label", "Ver evolución de esta aportación");
      g.title = "Ver evolución";
      g.innerHTML = '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 3v18h18"/><path d="M7 15l4-4 3 3 5-6"/></svg>';
      li.append(g);
    }
    li.dataset.resumen = `${tipo === "compra" ? "Compra" : "Venta"} ${fecha} · ${importe}`;
    return li;
  }

  function migas() {
    const m = $("migas");
    m.replaceChildren();
    const trozos = [["Grupos", () => { nav.g = nav.t = nav.i = null; pintar(); }]];
    if (nav.g !== null) trozos.push([grupo().nombre, () => { nav.t = nav.i = null; pintar(); }]);
    if (nav.t !== null) trozos.push([nombreTipo(nav.t), () => { nav.i = null; pintar(); }]);
    if (nav.i !== null) trozos.push([instrumento().nombre, null]);
    trozos[trozos.length - 1][1] = null; // el último es donde estás: título, no enlace
    trozos.forEach(([texto, alPulsar], k) => {
      if (k) m.append(Object.assign(document.createElement("span"), { textContent: "›", className: "sep" }));
      const e = alPulsar ? boton(texto) : Object.assign(document.createElement("span"), { textContent: texto, className: "actual" });
      if (alPulsar) e.addEventListener("click", alPulsar);
      m.append(e);
    });
  }

  function vacio(texto) {
    return Object.assign(document.createElement("li"), { className: "nota", textContent: texto });
  }

  function pintar() {
    migas();
    const acciones = $("acciones-ops");
    const lista = $("lista-ops");
    acciones.replaceChildren();
    lista.replaceChildren();
    $("barra-seleccion").hidden = true;

    if (nav.g === null) {
      acciones.append(boton("+ Grupo", { abrir: "d-grupo" }, "primario"));
      if (!DATOS.length) lista.append(vacio("Todavía no hay grupos."));
      DATOS.forEach((g, k) => lista.append(fila(g.nombre, plural(new Set(g.instrumentos.map((x) => x.tipo)).size, "instrumento", "instrumentos"), () => { nav.g = k; pintar(); })));
    } else if (nav.t === null) {
      acciones.append(boton("+ Instrumento", { abrir: "d-instrumento" }, "primario"), boton("Importar CSV", { abrir: "d-csv" }), boton("Borrar grupo", { borrarGrupo: "1" }, "peligro"));
      if (!grupo().instrumentos.length) lista.append(vacio("Este grupo no tiene operaciones."));
      tiposDelGrupo().forEach(([clave, nombre, n]) => lista.append(fila(nombre, plural(n, SINGULAR[clave] || "instrumento", PLURAL[clave] || "instrumentos"), () => { nav.t = clave; pintar(); })));
    } else if (nav.i === null) {
      acciones.append(boton("+ Instrumento", { abrir: "d-instrumento" }, "primario"));
      if (nav.t === "Accion") acciones.append(boton("Exportar todas las acciones", { exportarTipo: "Accion" }));
      grupo().instrumentos.forEach((x, k) => {
        if (x.tipo === nav.t) lista.append(fila(x.nombre, plural(x.ops.length, "operación", "operaciones"), () => { nav.i = k; pintar(); }));
      });
    } else {
      const mas = document.createElement("div");
      mas.className = "mas";
      const panel = document.createElement("div");
      panel.className = "mas-panel";
      panel.hidden = true;
      panel.append(boton("Exportar CSV", { exportar: "1" }), boton("Mover a otro grupo", { abrir: "d-mover" }), boton("Borrar instrumento", { borrarInstrumento: "1" }, "peligro"));
      const disparador = boton("⋯", { masMenu: "1" });
      disparador.setAttribute("aria-label", "Más acciones");
      disparador.title = "Más acciones";
      disparador.setAttribute("aria-haspopup", "true");
      disparador.setAttribute("aria-expanded", "false");
      mas.append(disparador, panel);
      acciones.append(boton("+ Añadir", { abrir: "d-anadir" }, "primario"), boton("Editar instrumento", { editarInstrumento: "1" }), mas);
      instrumento().ops.forEach((o) => lista.append(filaOperacion(o)));
    }
  }

  // Rellena el texto de contexto de cada diálogo según donde estés
  function preparar(id) {
    if (id === "d-anadir") {
      editando = null;
      $("titulo-anadir").textContent = "Añadir operación";
      for (const r of document.querySelectorAll("[name=tipo-op]")) r.disabled = false;
      $("ctx-anadir").textContent = `${instrumento().nombre} · ${grupo().nombre}`;
      error("error-anadir", "");
      $("op-fecha").value = new Date().toISOString().slice(0, 10);
      for (const c of ["op-part", "op-precio"]) $(c).value = "";
      $("op-comision").value = "0";
      mostrarTotal();
      mostrarVenderTodo();
    } else if (id === "d-grupo") {
      $("grupo-nombre").value = "";
      error("error-grupo", "");
    } else if (id === "d-instrumento") {
      $("ctx-instrumento").textContent = `Grupo: ${grupo().nombre}`;
      for (const c of ["inst-nombre", "inst-ident", "inst-ticker"]) $(c).value = "";
      $("inst-tipo").value = nav.t || "Fondo"; // si estás dentro de un tipo, ese tipo
      $("inst-divisa").value = "EUR";
      etiquetaIdentificador();
      error("error-instrumento", "");
    } else if (id === "d-csv") {
      $("ctx-csv").textContent = `Grupo: ${grupo().nombre}`;
      csv = null;
      $("archivo-csv").value = "";
      error("error-csv", "");
      paso = 1; mostrarPaso();
    } else if (id === "d-mover") {
      $("ctx-mover").textContent = `${instrumento().nombre} · ahora en ${grupo().nombre}`;
      const otros = DATOS.filter((_, k) => k !== nav.g);
      $("destino-mover").replaceChildren(...otros.map((g) => new Option(g.nombre, g.id)));
      error("error-mover", "");
      $("nota-mover").textContent = `Se moverán sus ${instrumento().ops.length} operaciones. Si el grupo destino ya tiene este instrumento, se sumarán a las suyas.`;
    } else if (id === "d-borrar") {
      const filas = [...document.querySelectorAll("#lista-ops input:checked")].map((c) => c.closest(".op").dataset.resumen);
      error("error-borrar", "");
      $("lista-borrar").replaceChildren(...filas.map((t) => Object.assign(document.createElement("li"), { textContent: t })));
    }
  }

  // Pestañas de sección
  const menuSec = $("menu-sec"), listaSec = document.querySelector(".pestanas");
  const abrirMenu = (abierto) => {
    listaSec.hidden = !abierto;
    menuSec.setAttribute("aria-expanded", String(abierto));
  };
  menuSec.addEventListener("click", (e) => { e.stopPropagation(); abrirMenu(listaSec.hidden); });
  document.addEventListener("click", () => abrirMenu(false));
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") abrirMenu(false); });

  for (const b of document.querySelectorAll(".pestanas button")) {
    b.addEventListener("click", () => {
      const seccion = b.dataset.seccion;
      $("menu-sec-nombre").textContent = b.textContent;
      abrirMenu(false);
      for (const t of document.querySelectorAll(".pestanas button")) t.setAttribute("aria-selected", String(t === b));
      $("s-evolucion").hidden = seccion !== "evolucion";
      $("periodos").hidden = seccion !== "evolucion";
      $("s-operaciones").hidden = seccion !== "operaciones";
      $("s-analisis").hidden = seccion !== "analisis";
      $("s-pasivos").hidden = seccion !== "pasivos";
      $("s-herramientas").hidden = seccion !== "herramientas";
      window.dispatchEvent(new CustomEvent("seccion", { detail: seccion }));
      window.dispatchEvent(new Event("resize")); // el gráfico se reajusta al volver
    });
  }

  // Editar: el mismo diálogo de añadir, con los datos de la operación. El instrumento y el tipo no se cambian.
  let editando = null; // {tipo, id} mientras el diálogo está en modo editar
  function abrirEditar(tipo, id) {
    const o = instrumento().ops.find((x) => x[0] === tipo && String(x[4]) === String(id))[6];
    preparar("d-anadir");
    editando = { tipo, id };
    $("titulo-anadir").textContent = "Editar operación";
    for (const r of document.querySelectorAll("[name=tipo-op]")) {
      r.checked = r.value === tipo;
      r.disabled = true;
    }
    $("op-fecha").value = o.fecha;
    $("op-part").value = String(o.participaciones);
    $("op-precio").value = String(o.precio);
    $("op-comision").value = String(o.comision || 0);
    mostrarTotal();
    mostrarVenderTodo();
    $("d-anadir").showModal();
  }
  document.addEventListener("click", (e) => {
    const b = e.target.closest("[data-editar]");
    if (b) abrirEditar(...b.dataset.editar.split(":"));
  });

  // Menú "Más": se abre con su botón y se cierra al elegir algo o al pulsar fuera
  document.addEventListener("click", (e) => {
    const abierto = document.querySelector(".mas-panel:not([hidden])");
    const disparador = e.target.closest("[data-mas-menu]");
    if (abierto && (disparador || !abierto.contains(e.target) || e.target.closest("button"))) {
      abierto.hidden = true;
      abierto.previousElementSibling.setAttribute("aria-expanded", "false");
      if (disparador) return; // el segundo toque en "Más" lo cierra
    }
    if (disparador) {
      const panel = disparador.nextElementSibling;
      panel.hidden = false;
      disparador.setAttribute("aria-expanded", "true");
    }
  });

  // Abrir diálogos (los botones de acciones se crean dinámicamente: delegación)
  document.addEventListener("click", (e) => {
    const b = e.target.closest("[data-abrir]");
    if (!b) return;
    preparar(b.dataset.abrir);
    $(b.dataset.abrir).showModal();
  });

  // El identificador cambia según el tipo: ISIN (fondo, ETF), ticker (acción, cripto) o código DGS (plan)
  const IDENTIFICADOR = { Fondo: "ISIN", ETF: "ISIN", Accion: "Ticker", Cripto: "Ticker (opcional)", Plan_pensiones: "Código DGS (ej. N5396)" };
  function etiquetaIdentificador() {
    $("inst-etiqueta-id").textContent = IDENTIFICADOR[$("inst-tipo").value] || "Identificador";
  }
  $("inst-tipo").addEventListener("change", etiquetaIdentificador);

  // Crear instrumento (o reutilizar el que tenga ese identificador) y abrirlo para añadirle operaciones;
  // si el servidor lo rechaza el diálogo sigue abierto
  $("crear-instrumento").addEventListener("click", async (e) => {
    e.preventDefault();
    if (!$("d-instrumento").querySelector("form").reportValidity()) return;
    try {
      const r = await fetch("/api/instrumentos", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          nombre: $("inst-nombre").value,
          tipo: $("inst-tipo").value,
          divisa: $("inst-divisa").value,
          identificador: $("inst-ident").value,
          ticker_yahoo: $("inst-ticker").value,
        }),
      });
      if (!r.ok) {
        const html = new DOMParser().parseFromString(await r.text(), "text/html");
        throw new Error(html.querySelector("p")?.textContent.trim() || r.statusText);
      }
      const inst = await r.json();
      const g = grupo().id;
      if (!creados.some((c) => c.grupo === g && c.inst.id === inst.id)) {
        creados.push({ grupo: g, inst: { id: inst.id, nombre: inst.nombre, divisa: inst.divisa, tipo: inst.tipo } });
      }
      $("d-instrumento").close();
      nav.t = inst.tipo;
      await recargar();
      nav.i = grupo().instrumentos.findIndex((x) => x.id === inst.id); // lo deja abierto
      pintar();
    } catch (err) {
      error("error-instrumento", err.message);
    }
  });

  // Crear grupo; si el servidor lo rechaza (nombre vacío o repetido) el diálogo sigue abierto
  $("crear-grupo").addEventListener("click", async (e) => {
    e.preventDefault();
    if (!$("d-grupo").querySelector("form").reportValidity()) return;
    try {
      await enviar("/api/grupos", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ nombre: $("grupo-nombre").value }),
      });
      $("d-grupo").close();
      await recargar();
    } catch (err) {
      error("error-grupo", err.message);
    }
  });

  // Mover el instrumento abierto a otro grupo; si el servidor lo rechaza el diálogo sigue abierto
  $("confirmar-mover").addEventListener("click", async (e) => {
    e.preventDefault();
    try {
      await enviar(`/api/instrumentos/${instrumento().id}/mover`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ origen: grupo().id, destino: Number($("destino-mover").value) }),
      });
      $("d-mover").close();
      nav.i = null; // ya no está en este grupo
      await recargar();
    } catch (err) {
      error("error-mover", err.message);
    }
  });

  // Borrar el grupo abierto (el servidor solo lo permite si está vacío)
  document.addEventListener("click", async (e) => {
    if (!e.target.closest("[data-borrar-grupo]")) return;
    const g = grupo();
    const n = g.instrumentos.reduce((t, x) => t + x.ops.length, 0);
    const aviso = n
      ? `¿Borrar el grupo «${g.nombre}» con sus ${plural(n, "operación", "operaciones")} (${plural(g.instrumentos.length, "instrumento", "instrumentos")})? Los instrumentos se conservan, pero las operaciones no se pueden recuperar.`
      : `¿Borrar el grupo «${g.nombre}»?`;
    if (!confirm(aviso)) return;
    try {
      await enviar(`/api/grupos/${g.id}?con_operaciones=1`, { method: "DELETE" });
      nav.g = nav.t = nav.i = null;
      await recargar();
    } catch (err) {
      alert(err.message);
    }
  });

  // Descargar las operaciones del instrumento abierto, en este grupo, como CSV reimportable
  document.addEventListener("click", (e) => {
    if (!e.target.closest("[data-exportar]")) return;
    window.location.href = `/api/instrumentos/${instrumento().id}/exportar?grupo=${grupo().id}`;
  });

  // Descargar en un solo CSV todos los instrumentos de un tipo (acciones) del grupo abierto
  document.addEventListener("click", (e) => {
    const b = e.target.closest("[data-exportar-tipo]");
    if (b) window.location.href = `/api/grupos/${grupo().id}/exportar?tipo=${encodeURIComponent(b.dataset.exportarTipo)}`;
  });

  // Editar nombre, identificador y ticker de Yahoo del instrumento abierto
  document.addEventListener("click", async (e) => {
    if (!e.target.closest("[data-editar-instrumento]")) return;
    try {
      const d = await pedir(`/api/instrumentos/${instrumento().id}`);
      $("ctx-editar-inst").textContent = `${d.tipo} · ${d.divisa}`;
      $("ed-etiqueta-id").textContent = IDENTIFICADOR[d.tipo] || "Identificador";
      $("ed-nombre").value = d.nombre;
      $("ed-ident").value = d.identificador;
      $("ed-ticker").value = d.ticker_yahoo;
      error("error-editar-inst", "");
      $("d-editar-inst").showModal();
    } catch (err) {
      alert(err.message);
    }
  });
  $("guardar-inst").addEventListener("click", async (e) => {
    e.preventDefault();
    if (!$("d-editar-inst").querySelector("form").reportValidity()) return;
    try {
      await enviar(`/api/instrumentos/${instrumento().id}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ nombre: $("ed-nombre").value, identificador: $("ed-ident").value, ticker_yahoo: $("ed-ticker").value }),
      });
      const id = instrumento().id;
      const k = creados.findIndex((c) => c.inst.id === id);
      if (k >= 0) creados.splice(k, 1); // se vuelve a leer del servidor (si ya tiene operaciones)
      $("d-editar-inst").close();
      await recargar();
    } catch (err) {
      error("error-editar-inst", err.message);
    }
  });

  // Borrar el instrumento entero (todas sus operaciones, en todos los grupos, y sus precios)
  document.addEventListener("click", async (e) => {
    if (!e.target.closest("[data-borrar-instrumento]")) return;
    const x = instrumento();
    if (!confirm(`¿Borrar «${x.nombre}» con todas sus operaciones (en todos los grupos) y su histórico de precios? No se puede deshacer.`)) return;
    try {
      await enviar(`/api/instrumentos/${x.id}`, { method: "DELETE" });
      nav.i = null;
      await recargar();
    } catch (err) {
      alert(err.message);
    }
  });

  // Selección múltiple de operaciones
  $("lista-ops").addEventListener("change", () => {
    const n = document.querySelectorAll("#lista-ops input:checked").length;
    $("barra-seleccion").hidden = n === 0;
    $("n-seleccion").textContent = plural(n, "seleccionada", "seleccionadas");
  });

  // Importe de la operación mientras se escribe: participaciones × precio (± comisión), para que
  // el usuario compruebe de un vistazo que los datos están bien. Solo es visual; el servidor recalcula.
  const leer = (id) => {
    const t = $(id).value.trim().replace(",", ".");
    return t !== "" && Number.isFinite(Number(t)) ? Number(t) : null;
  };
  function mostrarTotal() {
    const n = leer("op-part"), precio = leer("op-precio"), com = leer("op-comision") || 0;
    const p = $("total-op");
    p.hidden = n === null || precio === null;
    if (p.hidden) return;
    const venta = document.querySelector("[name=tipo-op]:checked").value === "venta";
    const d = instrumento().divisa;
    const total = n * precio + (venta ? -com : com);
    p.textContent = `${numero.format(n)} × ${dinero(precio, d)} = ${importe(n * precio, d)}` +
      (com ? ` ${venta ? "−" : "+"} comisión ${importe(com, d)} = ${importe(total, d)}` : "") +
      (venta ? " (cobrado)" : " (invertido)");
  }
  for (const id of ["op-part", "op-precio", "op-comision"]) $(id).addEventListener("input", mostrarTotal);
  for (const r of document.querySelectorAll("[name=tipo-op]")) r.addEventListener("change", () => { mostrarTotal(); mostrarVenderTodo(); });

  // "Vender todo": al elegir Venta, un botón rellena las participaciones con todo lo que queda de este
  // instrumento en el grupo. Solo al añadir (no al editar) y no en modo privado (enseñaría la cantidad).
  function mostrarVenderTodo() {
    const b = $("vender-todo");
    const venta = document.querySelector("[name=tipo-op]:checked").value === "venta";
    const pos = editando ? null : instrumento().posicion;
    b.hidden = !(venta && !estado.privado && pos && Number(pos) > 0);
    if (!b.hidden) b.textContent = `Vender todo (${numero.format(Number(pos))} part.)`;
  }
  $("vender-todo").addEventListener("click", () => {
    $("op-part").value = instrumento().posicion;
    mostrarTotal();
    $("op-precio").focus();
  });

  // Guardar una operación nueva. Si el servidor la rechaza, el diálogo sigue abierto con el motivo.
  $("guardar-op").addEventListener("click", async (e) => {
    e.preventDefault();
    if (!$("d-anadir").querySelector("form").reportValidity()) return;
    const cuerpo = {
      ...(editando ? {} : {
        tipo: document.querySelector("[name=tipo-op]:checked").value,
        instrumento: instrumento().id,
        grupo: grupo().id,
      }),
      fecha: $("op-fecha").value,
      participaciones: $("op-part").value,
      precio: $("op-precio").value,
      comision: $("op-comision").value || "0",
    };
    try {
      await enviar(editando ? `/api/operaciones/${editando.tipo}/${editando.id}` : "/api/operaciones", {
        method: editando ? "PUT" : "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(cuerpo),
      });
      $("d-anadir").close();
      await recargar();
    } catch (err) {
      error("error-anadir", err.message);
    }
  });

  // Borrar las operaciones marcadas, una a una; las que fallen se quedan y se avisa del motivo
  $("confirmar-borrar").addEventListener("click", async (e) => {
    e.preventDefault();
    const marcadas = [...document.querySelectorAll("#lista-ops input:checked")].map((c) => c.closest(".op"));
    const fallos = [];
    for (const li of marcadas) {
      try {
        await enviar(`/api/operaciones/${li.dataset.tipo}/${li.dataset.id}`, { method: "DELETE" });
      } catch (err) {
        fallos.push(`${li.dataset.resumen}: ${err.message}`);
      }
    }
    await recargar();
    if (fallos.length) error("error-borrar", fallos.join(" · "));
    else $("d-borrar").close();
  });

  // Asistente CSV: 1) elegir fichero (el servidor lo lee sin guardar) 2) vista previa 3) confirmar
  let paso = 1;
  let csv = null; // {archivo, previa} del fichero elegido
  const esIbkr = () => csv && csv.previa.formato === "ibkr"; // Flex Query de Interactive Brokers (acciones)
  const esBitvavo = () => csv && csv.previa.formato === "bitvavo"; // historial de Bitvavo (bitcoin)
  const esPropio = () => csv && csv.previa.formato === "propio"; // CSV exportado por esta aplicación
  // El CSV propio puede traer varios instrumentos: se junta todo para enseñarlo
  const resumenPropio = (p) => {
    const ins = p.instrumentos;
    const suma = (k) => ins.reduce((t, x) => t + x[k].length, 0);
    return {
      nombre: ins.length === 1 ? ins[0].nombre : plural(ins.length, "instrumento", "instrumentos"),
      nuevos: ins.filter((x) => !x.existente).length,
      compras: suma("compras"), ventas: suma("ventas"), envios: suma("envios"),
      ops: ins.flatMap((x) => [...x.compras.map((o) => ["Compra", o]), ...x.ventas.map((o) => ["Venta", o]), ...x.envios.map((o) => ["Envío", o])].map(([t, o]) => [t, o, x])),
    };
  };
  const nombreCsv = () => (esIbkr() ? "Interactive Brokers" : esBitvavo() ? "Bitvavo" : esPropio() ? resumenPropio(csv.previa).nombre : csv.previa.existente || $("csv-nombre").value).trim();
  function mostrarPaso() {
    for (const s of document.querySelectorAll("#asistente [data-paso]")) s.hidden = Number(s.dataset.paso) !== paso;
    document.querySelectorAll(".pasos li").forEach((li, i) => li.classList.toggle("activo", i + 1 === paso));
    $("csv-atras").hidden = paso === 1;
    $("csv-sig").textContent = paso === 3 ? "Importar" : "Siguiente";
    $("csv-sig").disabled = !csv || (paso === 2 && !nombreCsv());
  }
  // Los errores del servidor llegan como página HTML: se enseña solo el mensaje
  async function subirCsv(url, cuerpo) {
    const r = await fetch(url, { method: "POST", body: cuerpo });
    if (r.ok) return r.json();
    const html = new DOMParser().parseFromString(await r.text(), "text/html");
    throw new Error(html.querySelector("p")?.textContent.trim() || r.statusText);
  }
  const formCsv = (extra) => {
    const f = new FormData();
    f.append("archivo", csv.archivo);
    f.append("grupo", grupo().nombre);
    for (const [k, v] of Object.entries(extra || {})) f.append(k, v);
    return f;
  };

  async function elegirCsv(archivo) {
    csv = null;
    error("error-csv", "");
    mostrarPaso();
    try {
      csv = { archivo };
      csv.previa = await subirCsv("/api/importar/vista-previa", formCsv());
      if (esIbkr() && !csv.previa.operaciones.length) {
        const n = csv.previa.repetidas;
        csv = null;
        throw new Error(`Las ${plural(n, "operación", "operaciones")} del fichero ya están en el grupo ${grupo().nombre}.`);
      }
      if (esBitvavo() && !csv.previa.compras.length && !csv.previa.envios.length) {
        const n = csv.previa.repetidas;
        csv = null;
        throw new Error(`Las ${plural(n, "operación", "operaciones")} del fichero ya están en el grupo ${grupo().nombre}.`);
      }
      if (csv.previa.ya_importado) {
        const nombre = csv.previa.existente;
        csv = null;
        throw new Error(`${nombre} ya tiene compras en el grupo ${grupo().nombre}; bórralas antes de reimportar.`);
      }
    } catch (err) {
      csv = null;
      error("error-csv", `${archivo.name}: ${err.message}`);
      return;
    }
    const p = csv.previa;
    if (esIbkr()) {
      $("csv-fondo").replaceChildren(
        Object.assign(document.createElement("strong"), { textContent: "Interactive Brokers" }),
        ` · ${plural(p.nuevos.length, "instrumento nuevo", "instrumentos nuevos")}`);
      $("csv-nombre-campo").hidden = $("csv-ticker-campo").hidden = true;
      $("csv-validas").textContent = plural(p.operaciones.length, "operación", "operaciones");
      $("csv-ignoradas").textContent = plural(p.ignoradas, "ignorada", "ignoradas") + (p.repetidas ? ` · ${plural(p.repetidas, "ya estaba", "ya estaban")}` : "");
      const filas = p.operaciones.slice(0, 4).map((o) => Object.assign(document.createElement("li"), {
        textContent: `${fechaOp.format(new Date(o.fecha + "T00:00:00")).replace(/\./g, "")} · ${o.lado === "BUY" ? "Compra" : "Venta"} ${o.simbolo} · ${numero.format(o.participaciones)} part. a ${dinero(o.precio, o.divisa)}`,
      }));
      if (p.operaciones.length > 4) filas.push(Object.assign(document.createElement("li"), { className: "nota", textContent: `… ${p.operaciones.length - 4} más` }));
      $("csv-lista").replaceChildren(...filas);
      paso = 2;
      return mostrarPaso();
    }
    if (esPropio()) {
      const r = resumenPropio(p);
      $("csv-fondo").replaceChildren(
        Object.assign(document.createElement("strong"), { textContent: r.nombre }),
        ` · ${plural(r.nuevos, "instrumento nuevo", "instrumentos nuevos")}`);
      $("csv-nombre-campo").hidden = $("csv-ticker-campo").hidden = true;
      $("csv-validas").textContent = [plural(r.compras, "compra", "compras"), r.ventas && plural(r.ventas, "venta", "ventas"), r.envios && plural(r.envios, "envío", "envíos")].filter(Boolean).join(" · ");
      $("csv-ignoradas").textContent = "";
      const fecha = (f) => fechaOp.format(new Date(f + "T00:00:00")).replace(/\./g, "");
      const filas = r.ops.slice(0, 4).map(([t, o, x]) => Object.assign(document.createElement("li"), {
        textContent: `${fecha(o.fecha)} · ${t} ${p.instrumentos.length > 1 ? x.nombre + " · " : ""}${numero.format(o.cantidad)}` + (o.precio === null ? "" : ` a ${dinero(o.precio, x.divisa)}`),
      }));
      if (r.ops.length > 4) filas.push(Object.assign(document.createElement("li"), { className: "nota", textContent: `… ${r.ops.length - 4} más` }));
      $("csv-lista").replaceChildren(...filas);
      paso = 2;
      return mostrarPaso();
    }
    if (esBitvavo()) {
      $("csv-fondo").replaceChildren(
        Object.assign(document.createElement("strong"), { textContent: "Bitvavo" }), " · Bitcoin");
      $("csv-nombre-campo").hidden = $("csv-ticker-campo").hidden = true;
      $("csv-validas").textContent = `${plural(p.compras.length, "compra", "compras")} · ${plural(p.envios.length, "envío", "envíos")}`;
      $("csv-ignoradas").textContent = p.repetidas ? plural(p.repetidas, "ya estaba", "ya estaban") : "";
      const fecha = (f) => fechaOp.format(new Date(f + "T00:00:00")).replace(/\./g, "");
      const btc = ocultable(new Intl.NumberFormat("es-ES", { maximumFractionDigits: 8 })); // las comisiones de red son de millonésimas
      const filas = [
        ...p.compras.slice(0, 3).map((c) => `${fecha(c.fecha)} · Compra ${btc.format(c.participaciones)} BTC a ${dinero(c.precio, "EUR")}`),
        ...p.envios.slice(0, 1).map((e) => `${fecha(e.fecha)} · Envío ${btc.format(e.enviado)} BTC (comisión de red ${btc.format(e.comision)} BTC)`),
      ].map((textContent) => Object.assign(document.createElement("li"), { textContent }));
      const mas = p.compras.length + p.envios.length - filas.length;
      if (mas > 0) filas.push(Object.assign(document.createElement("li"), { className: "nota", textContent: `… ${mas} más` }));
      $("csv-lista").replaceChildren(...filas);
      paso = 2;
      return mostrarPaso();
    }
    $("csv-fondo").replaceChildren(
      Object.assign(document.createElement("strong"), { textContent: p.isin }),
      ` · ${p.existente ? p.existente + " (ya existe)" : "instrumento nuevo"} · ${p.divisa}`);
    $("csv-nombre-campo").hidden = $("csv-ticker-campo").hidden = !!p.existente;
    $("csv-nombre").value = $("csv-ticker").value = "";
    $("csv-validas").textContent = plural(p.compras.length, "válida", "válidas");
    $("csv-ignoradas").textContent = plural(p.ignoradas, "ignorada", "ignoradas");
    const lineas = p.compras.slice(0, 4).map((c) => Object.assign(document.createElement("li"), {
      textContent: `${fechaOp.format(new Date(c.fecha + "T00:00:00")).replace(/\./g, "")} · ${numero.format(c.participaciones)} part. a ${dinero(c.precio, p.divisa)}`,
    }));
    if (p.compras.length > 4) lineas.push(Object.assign(document.createElement("li"), { className: "nota", textContent: `… ${p.compras.length - 4} más` }));
    $("csv-lista").replaceChildren(...lineas);
    paso = 2;
    mostrarPaso();
  }

  $("elegir-csv").addEventListener("click", () => $("archivo-csv").click());
  $("archivo-csv").addEventListener("change", (e) => e.target.files[0] && elegirCsv(e.target.files[0]));
  $("zona-csv").addEventListener("dragover", (e) => e.preventDefault());
  $("zona-csv").addEventListener("drop", (e) => {
    e.preventDefault();
    if (e.dataTransfer.files[0]) elegirCsv(e.dataTransfer.files[0]);
  });
  $("csv-nombre").addEventListener("input", mostrarPaso);

  $("csv-sig").addEventListener("click", async () => {
    error("error-csv", "");
    if (paso === 2) {
      const p = csv.previa;
      if (esIbkr()) {
        $("resumen-csv").replaceChildren(
          `Se añadirán ${plural(p.operaciones.length, "operación", "operaciones")} de acciones (${plural(p.nuevos.length, "instrumento nuevo", "instrumentos nuevos")}) al grupo `,
          Object.assign(document.createElement("strong"), { textContent: grupo().nombre }), ".");
        $("nota-csv").textContent = p.nota;
        paso = 3;
        return mostrarPaso();
      }
      if (esPropio()) {
        const r = resumenPropio(p);
        $("resumen-csv").replaceChildren(
          `Se añadirán ${plural(r.ops.length, "operación", "operaciones")} de `,
          Object.assign(document.createElement("strong"), { textContent: r.nombre }),
          " al grupo ",
          Object.assign(document.createElement("strong"), { textContent: grupo().nombre }), ".");
        $("nota-csv").textContent = r.nuevos ? `Se crearán ${plural(r.nuevos, "instrumento nuevo", "instrumentos nuevos")} con los datos del CSV.` : "";
        paso = 3;
        return mostrarPaso();
      }
      if (esBitvavo()) {
        $("resumen-csv").replaceChildren(
          `Se añadirán ${plural(p.compras.length, "compra", "compras")} y ${plural(p.envios.length, "envío", "envíos")} de bitcoin al grupo `,
          Object.assign(document.createElement("strong"), { textContent: grupo().nombre }), ".");
        $("nota-csv").textContent = "El envío a la billetera no es una venta: solo su comisión de red resta de la posición. " + p.nota;
        paso = 3;
        return mostrarPaso();
      }
      $("resumen-csv").replaceChildren(
        `Se añadirán ${plural(p.compras.length, "compra", "compras")} de `,
        Object.assign(document.createElement("strong"), { textContent: nombreCsv() }),
        ` (${importe(p.invertido, p.divisa)} invertidos) al grupo `,
        Object.assign(document.createElement("strong"), { textContent: grupo().nombre }), ".");
      $("nota-csv").textContent = p.ignoradas ? `Las ${plural(p.ignoradas, "orden", "órdenes")} “En curso” o “Rechazada” se ignoran.` : "";
      paso = 3;
      return mostrarPaso();
    }
    $("csv-sig").disabled = true;
    $("csv-sig").textContent = "Importando y bajando precios…";
    try {
      await subirCsv("/api/importar", formCsv({ nombre: nombreCsv(), ticker_yahoo: $("csv-ticker").value.trim() }));
      $("d-csv").close();
      await recargar();
    } catch (err) {
      error("error-csv", err.message);
      $("csv-sig").disabled = false;
      mostrarPaso();
    }
  });
  $("csv-atras").addEventListener("click", () => { paso--; error("error-csv", ""); mostrarPaso(); });

  // Carga inicial: si el servidor no responde se avisa en la propia lista
  (async () => {
    try {
      RAW = await pedir("/api/operaciones");
      DATOS = preparaDatos(RAW);
      pintar();
    } catch (e) {
      $("lista-ops").replaceChildren(vacio("No se pudo cargar: " + e.message));
    }
  })();

  // Al activar o quitar el modo privado se vuelven a preparar los textos de la lista
  window.addEventListener("privacidad", () => {
    if (!RAW) return;
    DATOS = preparaDatos(RAW);
    pintar();
  });
})();
