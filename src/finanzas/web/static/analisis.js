"use strict";
// Pestaña Análisis: primero se elige qué analizar (toda la cartera por defecto, o un grupo) y debajo está el
// gráfico de ganancia por mes o año (GET /api/analisis). Arriba del gráfico se afina con el tipo
// y el instrumento; no hay tablas: el detalle de un periodo sale al tocar su barra.
(() => {
  const $ = (id) => document.getElementById(id);
  const TIPOS = [["Fondo", "Fondos"], ["ETF", "ETFs"], ["Accion", "Acciones"], ["Cripto", "Cripto"], ["Plan_pensiones", "Planes de pensiones"]];
  const mesAnio = new Intl.DateTimeFormat("es-ES", { month: "short", year: "numeric" });
  const mesCorto = new Intl.DateTimeFormat("es-ES", { month: "short" });
  const mesLargo = new Intl.DateTimeFormat("es-ES", { month: "long", year: "numeric" });

  let opciones = null; // /api/opciones: grupos e instrumentos con operaciones
  let grupo = "todos"; // "todos" (toda la cartera) o el id del grupo
  let tipo = ""; // "" = todos
  let instrumento = ""; // "" = todos
  let gran = "mes";
  let vista = "rentabilidad"; // "rentabilidad" o "flujo" (aportado − vendido, siempre en euros)
  let anio = null; // año que se ve en la vista mensual; null = el más reciente
  let sel = null; // periodo elegido ("2026-03" o "2026"); null = el más reciente
  let datos = null;
  let grafico = null;
  let peticion = 0; // descarta respuestas viejas si el usuario cambia rápido

  const formato = (divisa) => {
    const opts = { maximumFractionDigits: 0, signDisplay: "exceptZero" };
    let f;
    try {
      f = new Intl.NumberFormat("es-ES", { style: "currency", currency: divisa, ...opts });
    } catch (e) {
      f = new Intl.NumberFormat("es-ES", opts);
    }
    return { format: (n) => (estado.privado ? OCULTO : f.format(n)) };
  };
  const porcentaje = (r) => (r === null || r === undefined ? "–" : pct.format(r));
  const el = (tag, props, ...hijos) => {
    const e = Object.assign(document.createElement(tag), props || {});
    e.append(...hijos);
    return e;
  };

  function etiqueta(f) {
    const base = f.periodo.length === 4 ? f.periodo : mesAnio.format(aFecha(f.periodo + "-01")).replace(/\./g, "");
    return f.parcial ? `${base} (en curso)` : base;
  }
  function titulo(f) {
    const base = f.periodo.length === 4 ? f.periodo : mesLargo.format(aFecha(f.periodo + "-01"));
    return f.parcial ? `${base}, hasta hoy` : base;
  }

  // ---- Selección ----
  function pintarGrupos() {
    const c = $("an-grupos");
    c.replaceChildren();
    const con = new Set(opciones.instrumentos.flatMap((i) => i.grupos));
    const botones = [["todos", "Toda la cartera"], ...opciones.grupos.filter((g) => con.has(g.id)).map((g) => [g.id, g.nombre])];
    for (const [id, nombre] of botones) {
      const b = el("button", { type: "button", textContent: nombre });
      b.setAttribute("aria-pressed", String(grupo === id));
      b.addEventListener("click", () => { grupo = id; tipo = instrumento = ""; sel = null; pintarSelectores(); cargar(); });
      c.append(b);
    }
  }

  const delGrupo = () => opciones.instrumentos.filter((i) => grupo === "todos" || i.grupos.includes(grupo));

  function opcion(valor, texto) {
    return el("option", { value: valor, textContent: texto });
  }

  function pintarSelectores() {
    pintarGrupos();
    $("an-vacio").hidden = true;
    $("an-detalle").hidden = false;
    const instr = delGrupo();
    const tipos = TIPOS.filter(([k]) => instr.some((i) => i.tipo === k));
    $("an-tipo").replaceChildren(opcion("", "Todos los tipos"), ...tipos.map(([k, n]) => opcion(k, n)));
    $("an-tipo").value = tipo;
    const lista = instr.filter((i) => !tipo || i.tipo === tipo);
    $("an-instrumento").replaceChildren(opcion("", "Todos los instrumentos"), ...lista.map((i) => opcion(String(i.id), i.nombre)));
    $("an-instrumento").value = instrumento;
    for (const b of document.querySelectorAll("#granularidad button")) b.setAttribute("aria-selected", String(b.dataset.gran === gran));
    $("an-modo").textContent = vista === "flujo" ? "Ver rentabilidad" : "Ver flujo";
  }

  async function cargar() {
    const mia = ++peticion;
    const p = new URLSearchParams({ granularidad: gran });
    if (grupo !== "todos") p.set("grupo", grupo);
    if (tipo) p.set("tipo", tipo);
    if (instrumento) p.set("instrumento", instrumento);
    let r;
    try {
      r = await pedir("/api/analisis?" + p);
    } catch (e) {
      if (mia !== peticion) return;
      datos = null;
      pintar(e.message || "No se pudo cargar el análisis");
      return;
    }
    if (mia !== peticion) return;
    datos = r;
    if (!datos.filas.some((f) => f.periodo === sel)) sel = null;
    pintar();
  }

  // ---- Gráfico ----
  function pintar(error) {
    const msg = $("mensaje-an");
    const flujo = vista === "flujo";
    const lista = datos ? (flujo ? datos.flujo : datos.filas) : [];
    const vacio = !error && datos && !lista.length;
    msg.hidden = !error && !vacio;
    msg.textContent = error || (flujo ? "Todavía no hay operaciones." : "Todavía no hay datos: hacen falta operaciones y precios.");
    $("resumen-an").hidden = !datos || vacio || !!error;
    $("canvas-an").parentElement.hidden = !datos || vacio || !!error;
    if (!datos || vacio || error) {
      if (grafico) { grafico.destroy(); grafico = null; }
      return;
    }
    // Vista mensual: solo los meses del año elegido (con muchos meses se pierde el foco)
    const anios = [...new Set(lista.map((f) => f.periodo.slice(0, 4)))];
    if (!anios.includes(anio)) anio = anios[anios.length - 1];
    pintarAnios(anios);
    const filas = gran === "mes" ? lista.filter((f) => f.periodo.startsWith(anio)) : lista;
    const actual = filas.find((f) => f.periodo === sel) || filas[filas.length - 1];
    sel = actual.periodo;
    const din = formato(datos.divisa);
    const eur = formato("EUR");
    const r = $("resumen-an");
    if (flujo) {
      r.replaceChildren(
        el("span", { className: "periodo", textContent: titulo(actual) }),
        el("strong", { className: signo(actual.neto), textContent: eur.format(actual.neto) }),
        el("span", { textContent: `Aportado ${eur.format(actual.aportado).replace("+", "")} · Vendido ${eur.format(actual.vendido).replace("+", "")}` }),
      );
    } else {
      r.replaceChildren(
        el("span", { className: "periodo", textContent: titulo(actual) }),
        el("strong", { className: signo(actual.total), textContent: din.format(actual.total) }),
        el("span", { className: actual.rentabilidad === null ? "" : signo(actual.rentabilidad), textContent: porcentaje(actual.rentabilidad) }),
      );
    }
    // Vista mensual: siempre los 12 meses del año, vacíos los que no tienen datos
    let casillas = filas.map((f) => ({ f, texto: etiqueta(f) }));
    let nota = "";
    if (gran === "mes") {
      casillas = Array.from({ length: 12 }, (_, k) => {
        const clave = `${anio}-${String(k + 1).padStart(2, "0")}`;
        return { f: filas.find((x) => x.periodo === clave) || null, texto: mesCorto.format(aFecha(clave + "-01")).replace(/\./g, "") };
      });
      const primera = casillas.findIndex((c) => c.f);
      if (primera > 0 && anio === anios[0]) nota = `Sin posición antes de ${mesLargo.format(aFecha(`${anio}-${String(primera + 1).padStart(2, "0")}-01`)).split(" ")[0]}.`;
    }
    $("nota-an").hidden = !nota;
    $("nota-an").textContent = nota;
    pintarGrafico(casillas);
  }

  function pintarAnios(anios) {
    const c = $("an-anios");
    c.hidden = gran !== "mes" || anios.length < 2;
    c.replaceChildren();
    for (const a of anios) {
      const b = el("button", { type: "button", textContent: a });
      b.setAttribute("aria-pressed", String(a === anio));
      b.addEventListener("click", () => { anio = a; sel = null; pintar(); });
      c.append(b);
    }
  }

  // Escribe la rentabilidad encima (o debajo, si es negativa) de cada barra: una barra casi plana
  // se lee como "0,1 %" en vez de parecer un hueco.
  const ANCHO_ESTRECHO = 480; // por debajo (móvil) el gráfico se simplifica
  const UMBRAL_PLANA = 0.003; // 0,3 %
  // Sobre las barras va sin signo: el verde o el rojo ya dicen si sube o baja
  const pctSinSigno = new Intl.NumberFormat("es-ES", { style: "percent", minimumFractionDigits: 1, maximumFractionDigits: 1 });
  let ayudaBarras = null; // cómo leer y escribir cada barra en la vista actual
  const etiquetasBarras = {
    id: "etiquetasBarras",
    afterDatasetsDraw(chart) {
      const { ctx } = chart;
      const barras = chart.getDatasetMeta(0).data;
      if (barras.length > 14) return;
      const { casillas } = chart.options;
      const { valorDe, textoDe, umbral } = ayudaBarras; // fuera de options: Chart.js ejecutaría las funciones
      // En pantalla estrecha solo se escriben la barra elegida y el mejor y el peor periodo
      let visibles = null;
      if (chart.width < ANCHO_ESTRECHO) {
        const con = casillas.map((c, k) => [k, c.f]).filter(([, f]) => f);
        const val = (f) => valorDe(f) ?? 0;
        visibles = new Set(con.filter(([, f]) => f.periodo === sel).map(([k]) => k));
        // Las barras casi planas siempre llevan texto: son difíciles de tocar
        con.filter(([, f]) => Math.abs(val(f)) < umbral).forEach(([k]) => visibles.add(k));
        if (con.length) {
          visibles.add(con.reduce((a, b) => (val(b[1]) > val(a[1]) ? b : a))[0]);
          visibles.add(con.reduce((a, b) => (val(b[1]) < val(a[1]) ? b : a))[0]);
        }
      }
      ctx.save();
      ctx.font = `${visibles ? 10 : 11}px system-ui, sans-serif`;
      ctx.fillStyle = css("--texto");
      ctx.textAlign = "center";
      barras.forEach((b, k) => {
        const f = casillas[k].f;
        if (!f || (visibles && !visibles.has(k))) return;
        const v = valorDe(f) ?? 0;
        ctx.textBaseline = v >= 0 ? "bottom" : "top";
        ctx.fillText(textoDe(f), b.x, v >= 0 ? Math.min(b.y, chart.scales.y.getPixelForValue(0)) - 3 : Math.max(b.y, chart.scales.y.getPixelForValue(0)) + 3);
      });
      ctx.restore();
    },
  };

  function pintarGrafico(casillas) {
    if (grafico) { grafico.destroy(); grafico = null; }
    const flujo = vista === "flujo";
    const din = formato(datos.divisa);
    const eur = formato("EUR");
    const eje = { color: css("--suave") };
    // Valor de cada barra y texto que lleva encima, según la vista
    const valor = (f) => (!f ? null : flujo ? f.neto : f.rentabilidad === null ? 0 : f.rentabilidad);
    const textoDe = (f) => (flujo ? eur.format(Math.abs(f.neto)).replace("+", "") : f.rentabilidad === null ? "–" : pctSinSigno.format(Math.abs(f.rentabilidad)));
    const color = (f) => css(valor(f) >= 0 ? "--sube" : "--baja") + (f && f.periodo === sel ? "" : "88");
    ayudaBarras = { valorDe: valor, textoDe, umbral: flujo ? 50 : UMBRAL_PLANA }; // 50 € / 0,3 %: por debajo la barra casi no se ve
    grafico = new Chart($("canvas-an"), {
      type: "bar",
      data: { labels: casillas.map((c) => c.texto), datasets: [{ data: casillas.map((c) => valor(c.f)), backgroundColor: casillas.map((c) => color(c.f)), borderRadius: 3, categoryPercentage: 0.9, barPercentage: 0.85 }] },
      plugins: [etiquetasBarras],
      options: {
        casillas,
        layout: { padding: { top: 18, bottom: 6 } },
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        onClick: (_, items) => {
          const f = items.length && casillas[items[0].index].f;
          if (f) { sel = f.periodo; pintar(); }
        },
        plugins: {
          legend: { display: false },
          tooltip: {
            filter: (c) => !!casillas[c.dataIndex].f,
            callbacks: {
              title: (items) => titulo(casillas[items[0].dataIndex].f),
              label: (c) => {
                const f = casillas[c.dataIndex].f;
                if (flujo) return [`Neto: ${eur.format(f.neto)}`, `Aportado: ${eur.format(f.aportado)}`, `Vendido: ${eur.format(f.vendido)}`];
                return [`Rentabilidad: ${porcentaje(f.rentabilidad)}`, `Ganancia: ${din.format(f.total)}`, `Realizada: ${din.format(f.realizada)}`, `No realizada: ${din.format(f.no_realizada)}`];
              },
            },
          },
        },
        scales: {
          x: {
            ticks: {
              ...eje, maxTicksLimit: 12, maxRotation: 0,
              font: (c) => ({ size: c.chart.width < ANCHO_ESTRECHO ? 10 : 12 }),
              // En móvil la vista mensual usa la inicial del mes (E F M A…)
              callback(v) {
                const t = this.getLabelForValue(v);
                return gran === "mes" && this.chart.width < ANCHO_ESTRECHO ? t.charAt(0).toUpperCase() : t;
              },
            },
            grid: { display: false },
          },
          y: {
            ticks: {
              ...eje,
              maxTicksLimit: 6,
              font: (c) => ({ size: c.chart.width < ANCHO_ESTRECHO ? 10 : 12 }),
              callback: (v) => (flujo ? eur.format(v).replace("+", "") : pct.format(v)),
            },
            grid: { color: css("--rejilla") },
          },
        },
      },
    });
  }

  // ---- Eventos ----
  $("an-tipo").addEventListener("change", (e) => { tipo = e.target.value; instrumento = ""; sel = null; pintarSelectores(); cargar(); });
  $("an-instrumento").addEventListener("change", (e) => { instrumento = e.target.value; sel = null; cargar(); });
  $("an-modo").addEventListener("click", () => {
    vista = vista === "flujo" ? "rentabilidad" : "flujo";
    sel = null;
    pintarSelectores();
    pintar();
  });
  for (const b of document.querySelectorAll("#granularidad button")) {
    b.addEventListener("click", () => { gran = b.dataset.gran; sel = null; pintarSelectores(); cargar(); });
  }
  // Al entrar en la pestaña se leen de nuevo las opciones y los datos
  window.addEventListener("seccion", async (e) => {
    if (e.detail !== "analisis") return;
    try {
      opciones = await pedir("/api/opciones");
    } catch (err) {
      $("an-vacio").hidden = false;
      $("an-vacio").textContent = "No se pudieron cargar los grupos.";
      return;
    }
    if (grupo !== "todos" && !opciones.grupos.some((g) => g.id === grupo)) grupo = "todos";
    pintarSelectores();
    cargar();
  });
  window.addEventListener("privacidad", () => { if (datos && !$("s-analisis").hidden) pintar(); });
})();
