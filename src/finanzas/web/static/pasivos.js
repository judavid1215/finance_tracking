"use strict";
// Pestaña Pasivos: préstamos (hipoteca, préstamo personal) con cuota mensual calculada y generada por
// el servidor, y pignoraciones (importe fijo hasta que se dan por terminadas). Todo va ligado a un grupo.
// GET /api/pasivos; el resto de llamadas guardan de verdad (POST/DELETE bajo /api/pasivos).
(() => {
  const $ = (id) => document.getElementById(id);
  const mesAnio = new Intl.DateTimeFormat("es-ES", { month: "short", year: "numeric" });
  const dia = new Intl.DateTimeFormat("es-ES", { day: "numeric", month: "short", year: "numeric" });
  const num2 = new Intl.NumberFormat("es-ES", { style: "currency", currency: "EUR", maximumFractionDigits: 2 });
  const importe = (n) => (estado.privado ? OCULTO : num2.format(n));
  const interesFmt = new Intl.NumberFormat("es-ES", { maximumFractionDigits: 3 });
  const texto = (iso, fmt) => fmt.format(aFecha(iso)).replace(/\./g, "");
  const el = (tag, props, ...hijos) => {
    const e = Object.assign(document.createElement(tag), props || {});
    e.append(...hijos);
    return e;
  };

  let datos = null; // última respuesta de /api/pasivos
  let grupo = "todos"; // "todos" o id del grupo
  const abiertos = new Set(); // ids de pasivos desplegados, para que sobrevivan a repintar

  async function enviar(url, metodo, cuerpo) {
    const r = await fetch(url, {
      method: metodo,
      headers: cuerpo ? { "Content-Type": "application/json" } : undefined,
      body: cuerpo ? JSON.stringify(cuerpo) : undefined,
    });
    if (!r.ok) {
      const html = new DOMParser().parseFromString(await r.text(), "text/html");
      throw new Error(html.querySelector("p")?.textContent.trim() || r.statusText);
    }
  }
  function error(id, msg) {
    $(id).textContent = msg || "";
    $(id).hidden = !msg;
  }
  async function cargar() {
    try {
      datos = await pedir("/api/pasivos");
    } catch (e) {
      $("pa-vacio").hidden = false;
      $("pa-vacio").textContent = "No se pudieron cargar los pasivos.";
      return;
    }
    if (grupo !== "todos" && !datos.grupos.some((g) => g.id === grupo)) grupo = "todos";
    pintar();
  }

  // ---- Pintar ----
  function pintarGrupos() {
    const c = $("pa-grupos");
    c.replaceChildren();
    for (const [id, nombre] of [["todos", "Todos"], ...datos.grupos.map((g) => [g.id, g.nombre])]) {
      const b = el("button", { type: "button", textContent: nombre });
      b.setAttribute("aria-pressed", String(grupo === id));
      b.addEventListener("click", () => { grupo = id; pintar(); });
      c.append(b);
    }
  }

  function barra(p) {
    const hecho = p.importe ? Math.max(0, Math.min(1, 1 - p.saldo / p.importe)) : 0;
    const b = el("div", { className: "pa-barra" }, el("div", { style: `width:${(hecho * 100).toFixed(1)}%` }));
    b.title = `${(hecho * 100).toFixed(1)} % amortizado`;
    return b;
  }

  // Mi parte de la deuda: los importes de cada pasivo son los del banco (100 %).
  const parte = (p) => (p.porcentaje ?? 100) / 100;
  const compartido = (p) => parte(p) < 1;
  const pctTxt = (p) => `${interesFmt.format(p.porcentaje)} %`;

  function resumenLinea(p) {
    if (p.tipo === "Pignoracion") {
      if (p.fecha_cierre && p.fecha_cierre <= hoyISO()) return `Pignoración · terminada el ${texto(p.fecha_cierre, dia)}`;
      return `Pignoración · desde ${texto(p.fecha_inicio, dia)}`;
    }
    if (p.interes === null) return `Préstamo · terminado el ${texto(p.fecha_cierre, dia)}`;
    const partes = [`${interesFmt.format(p.interes)} %${p.variable ? " variable" : ""}`];
    if (compartido(p)) partes.push(`${pctTxt(p)} mío · banco ${importe(p.saldo)}`);
    if (p.cuota !== null) partes.push(`cuota ${importe(p.cuota)}${compartido(p) ? ` (mía ${importe(p.cuota * parte(p))})` : ""}`);
    if (p.fin_estimado) partes.push(`hasta ${texto(p.fin_estimado, mesAnio)}`);
    else if (p.saldo === 0) partes.push("pagado");
    return partes.join(" · ");
  }
  const hoyISO = () => new Date().toLocaleDateString("sv-SE");

  function detalle(p) {
    const caja = el("div", { className: "pa-detalle" });
    const acciones = el("div", { className: "acciones" });
    const boton = (txt, fn, clase) => {
      const b = el("button", { type: "button", textContent: txt, className: clase || "" });
      b.addEventListener("click", fn);
      return b;
    };
    const cerrado = p.fecha_cierre !== null && p.fecha_cierre <= hoyISO();
    if (p.tipo === "Prestamo") {
      acciones.append(boton("Cuadro", () => abrirCuadro(p)));
      acciones.append(boton("+ Extraordinaria", () => abrirExtra(p)));
      if (p.variable) acciones.append(boton("Cambiar interés", () => abrirInteres(p)));
    }
    if (p.tipo === "Prestamo") acciones.append(boton("Exportar amortización", () => { window.location.href = `/api/pasivos/${p.id}/exportar`; }));
    acciones.append(boton("Editar", () => abrirPasivo(p)));
    if (cerrado) acciones.append(boton("Reabrir", () => accion(() => enviar(`/api/pasivos/${p.id}/reabrir`, "POST"))));
    else acciones.append(boton("Terminar", () => {
      if (confirm(`¿Dar "${p.nombre}" por terminado? Su saldo pasa a 0 desde hoy.`)) accion(() => enviar(`/api/pasivos/${p.id}/cerrar`, "POST", {}));
    }));
    acciones.append(boton("Borrar", () => {
      if (confirm(`¿Borrar "${p.nombre}" con todos sus movimientos? No se puede deshacer.`)) accion(() => enviar(`/api/pasivos/${p.id}`, "DELETE"));
    }, "peligro"));
    caja.append(acciones);

    if (p.tipo === "Prestamo") {
      caja.append(el("p", { className: "nota", textContent:
        `${compartido(p) ? `Deuda compartida: mía el ${pctTxt(p)} (mi saldo ${importe(p.saldo * parte(p))}). Cifras del banco: ` : ""}Importe ${importe(p.importe)} · ${p.cuotas_pagadas} cuotas pagadas · capital ${importe(p.capital_pagado)} · intereses ${importe(p.intereses_pagados)}` }));
      if (p.variable && p.intereses_historial.length > 1) {
        const ul = el("ul", { className: "pa-movs" });
        for (const i of p.intereses_historial) {
          const li = el("li", {}, el("span", { textContent: `Interés desde ${texto(i.desde, dia)}` }), el("span", { textContent: `${interesFmt.format(i.interes)} %` }));
          if (i.desde !== p.fecha_inicio) {
            const x = el("button", { type: "button", textContent: "✕", title: "Quitar este cambio", className: "pa-x" });
            x.addEventListener("click", () => accion(() => enviar(`/api/pasivos/${p.id}/interes/${i.desde}`, "DELETE")));
            li.append(x);
          }
          ul.append(li);
        }
        caja.append(ul);
      }
      const vista = el("div", { className: "vista", role: "tablist" });
      for (const [clave, texto] of [["anual", "Por año"], ["acum", "Acumulado"]]) {
        const b = el("button", { type: "button", role: "tab", textContent: texto });
        b.dataset.vista = clave;
        b.setAttribute("aria-selected", String(vistaGraf === clave));
        b.addEventListener("click", () => {
          vistaGraf = clave;
          for (const o of vista.children) o.setAttribute("aria-selected", String(o === b));
          pintarGrafico(p, b.closest("details"));
        });
        vista.append(b);
      }
      caja.append(vista, el("div", { className: "pa-grafico" }, el("canvas")));
      const ul = el("ul", { className: "pa-movs" });
      for (const m of p.movimientos) {
        const extra = m.tipo === "Extraordinaria";
        const li = el("li", {},
          el("span", { textContent: `${texto(m.fecha, dia)} · ${extra ? `Extraordinaria (${m.modo === "cuota" ? "reduce cuota" : "reduce plazo"})` : "Cuota"}` }),
          el("span", { textContent: extra ? importe(m.capital) : `${importe(m.capital + m.intereses)} (int. ${importe(m.intereses)})` }));
        if (extra) {
          const ed = el("button", { type: "button", textContent: "✎", title: "Editar", className: "pa-x pa-ed" });
          ed.addEventListener("click", () => abrirExtra(p, m));
          li.append(ed);
          const x = el("button", { type: "button", textContent: "✕", title: "Quitar", className: "pa-x" });
          x.addEventListener("click", () => {
            if (confirm("¿Quitar esta amortización extraordinaria? Las cuotas se recalculan.")) accion(() => enviar(`/api/pasivos/${p.id}/movimientos/${m.id}`, "DELETE"));
          });
          li.append(x);
        }
        ul.append(li);
      }
      if (!p.movimientos.length) ul.append(el("li", {}, el("span", { className: "nota", textContent: "Todavía no hay cuotas." })));
      caja.append(ul);
    } else {
      caja.append(el("p", { className: "nota", textContent: `Importe fijo ${importe(p.importe)}. Sin cuotas ni intereses: pulsa Terminar cuando se cancele.` }));
    }
    return caja;
  }

  // Gráfico anual: capital amortizado frente a intereses, lo pagado en color pleno y lo previsto más suave.
  const graficos = new Map(); // id del pasivo -> Chart
  let vistaGraf = "anual"; // "anual" (barras por año) o "acum" (líneas acumuladas mes a mes)

  // Progreso acumulado: capital amortizado, intereses pagados y saldo pendiente, mes a mes.
  // La parte ya pagada va en línea continua y la prevista, a trazos.
  function graficoAcumulado(p, canvas) {
    let capital = 0, intereses = 0, pagadas = 0;
    const etiquetas = [p.fecha_inicio.slice(0, 7)];
    const cap = [0], int = [0], saldo = [p.importe];
    for (const c of p.calendario) {
      capital += c.capital;
      intereses += c.intereses;
      if (c.pagado) pagadas++;
      etiquetas.push(c.fecha.slice(0, 7));
      cap.push(Math.round(capital * 100) / 100);
      int.push(Math.round(intereses * 100) / 100);
      saldo.push(Math.max(0, Math.round((p.importe - capital) * 100) / 100));
    }
    const eje = { color: css("--suave") };
    const linea = (label, data, color) => ({
      label, data, borderColor: color, backgroundColor: color, borderWidth: 2, pointRadius: 0, tension: 0.2,
      segment: { borderDash: (ctx) => (ctx.p1DataIndex > pagadas ? [5, 4] : undefined) },
    });
    graficos.set(p.id, new Chart(canvas, {
      type: "line",
      data: {
        labels: etiquetas,
        datasets: [
          linea("Capital pagado", cap, css("--acento")),
          linea("Intereses pagados", int, css("--baja")),
          linea("Saldo pendiente", saldo, css("--suave")),
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: { labels: { color: css("--suave"), boxWidth: 10, font: { size: 11 } } },
          tooltip: {
            callbacks: {
              title: (items) => texto(items[0].label + "-01", mesAnio),
              label: (c) => `${c.dataset.label}: ${estado.privado ? OCULTO : num2.format(c.parsed.y)}`,
            },
          },
        },
        scales: {
          x: { ticks: { ...eje, maxRotation: 0, autoSkip: true, maxTicksLimit: 6, callback: function (v) { return this.getLabelForValue(v).slice(0, 4); } }, grid: { display: false } },
          y: { ticks: { ...eje, maxTicksLimit: 5, callback: (v) => (estado.privado ? "" : new Intl.NumberFormat("es-ES", { notation: "compact" }).format(v)) }, grid: { color: css("--rejilla") } },
        },
      },
    }));
  }
  function pintarGrafico(p, d) {
    const canvas = d.querySelector(".pa-grafico canvas");
    if (!canvas || typeof Chart === "undefined") return;
    if (graficos.has(p.id)) graficos.get(p.id).destroy();
    if (vistaGraf === "acum") return graficoAcumulado(p, canvas);
    const anios = {};
    for (const c of p.calendario) {
      const a = (anios[c.fecha.slice(0, 4)] ||= { cp: 0, ip: 0, cf: 0, if_: 0 });
      if (c.pagado) { a.cp += c.capital; a.ip += c.intereses; } else { a.cf += c.capital; a.if_ += c.intereses; }
    }
    const claves = Object.keys(anios).sort();
    const serie = (k) => claves.map((a) => Math.round(anios[a][k] * 100) / 100);
    const capital = css("--acento"), interes = css("--baja"), eje = { color: css("--suave") };
    const ds = (label, k, color, stack) => ({ label, data: serie(k), backgroundColor: color, stack, borderRadius: 2 });
    graficos.set(p.id, new Chart(canvas, {
      type: "bar",
      data: {
        labels: claves,
        datasets: [
          ds("Capital pagado", "cp", capital, "a"), ds("Intereses pagados", "ip", interes, "a"),
          ds("Capital previsto", "cf", capital + "66", "a"), ds("Intereses previstos", "if_", interes + "66", "a"),
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        plugins: {
          legend: { labels: { color: css("--suave"), boxWidth: 10, font: { size: 11 } } },
          tooltip: { callbacks: { label: (c) => `${c.dataset.label}: ${estado.privado ? OCULTO : num2.format(c.parsed.y)}` } },
        },
        scales: {
          x: { stacked: true, ticks: { ...eje, maxRotation: 0, autoSkip: true, maxTicksLimit: 8 }, grid: { display: false } },
          y: { stacked: true, ticks: { ...eje, maxTicksLimit: 5, callback: (v) => (estado.privado ? "" : new Intl.NumberFormat("es-ES", { notation: "compact" }).format(v)) }, grid: { color: css("--rejilla") } },
        },
      },
    }));
  }

  function pintar() {
    for (const g of graficos.values()) g.destroy();
    graficos.clear();
    pintarGrupos();
    const visibles = datos.pasivos.filter((p) => grupo === "todos" || p.grupo_id === grupo);
    const activos = visibles.filter((p) => p.saldo > 0);
    // Los totales son mi parte (importe × % de deuda de cada pasivo)
    $("pa-deuda").textContent = importe(activos.reduce((s, p) => s + p.saldo * parte(p), 0));
    $("pa-cuota").textContent = importe(activos.reduce((s, p) => s + (p.cuota || 0) * parte(p), 0));
    const prestamos = visibles.filter((p) => p.tipo === "Prestamo");
    const capitalPagado = prestamos.reduce((s, p) => s + p.capital_pagado * parte(p), 0);
    const prestado = prestamos.reduce((s, p) => s + p.importe * parte(p), 0);
    $("pa-capital").textContent = importe(capitalPagado);
    $("pa-capital-sub").textContent = prestado ? `${(capitalPagado / prestado * 100).toFixed(1).replace(".", ",")} % de lo prestado` : "";
    $("pa-intereses").textContent = importe(visibles.reduce((s, p) => s + (p.intereses_pagados || 0) * parte(p), 0));
    // Ratios. Deuda/activos: mi deuda frente al valor de las carteras en euros (sin deuda en el
    // denominador: es deuda / activos, no sobre patrimonio neto). Cuota/ingresos: solo con todo
    // a la vista, porque los ingresos no son de un grupo.
    const deuda = activos.reduce((s, p) => s + p.saldo * parte(p), 0);
    const cuota = activos.reduce((s, p) => s + (p.cuota || 0) * parte(p), 0);
    const pct = (x) => `${(x * 100).toFixed(1).replace(".", ",")} %`;
    const valor = datos.activos[String(grupo)] ?? null;
    $("pa-ratio-activos").textContent = valor ? pct(deuda / valor) : "–";
    $("pa-ratio-activos-sub").textContent = valor ? `activos ${importe(valor)}` : "sin valor de cartera en euros";
    const ingresos = datos.ingresos_mensuales;
    $("pa-ratio-ingresos").textContent = grupo === "todos" && ingresos ? pct(cuota / ingresos) : "–";
    $("pa-ratio-ingresos-sub").textContent = grupo !== "todos" ? "elige «Todos»" : ingresos ? `ingresos ${importe(ingresos)}/mes` : "indica tus ingresos";
    $("pa-vacio").hidden = visibles.length > 0;
    $("pa-vacio").textContent = "No hay pasivos todavía. Añade uno con «+ Pasivo».";

    const lista = $("pa-lista");
    lista.replaceChildren();
    let ultimo = null;
    for (const p of visibles) {
      if (grupo === "todos" && p.grupo_id !== ultimo) {
        lista.append(el("h3", { className: "pa-grupo", textContent: p.grupo }));
        ultimo = p.grupo_id;
      }
      const d = el("details", { className: "pasivo" });
      d.open = abiertos.has(p.id);
      d.addEventListener("toggle", () => {
        if (d.open) { abiertos.add(p.id); pintarGrafico(p, d); } else abiertos.delete(p.id);
      });
      d.append(
        el("summary", {},
          el("div", { className: "op-linea" }, el("strong", { textContent: p.nombre }), el("span", { className: "op-importe", textContent: importe(p.saldo * parte(p)) })),
          el("div", { className: "op-detalle", textContent: resumenLinea(p) }),
          p.tipo === "Prestamo" ? barra(p) : ""),
        detalle(p));
      lista.append(d);
      if (d.open) pintarGrafico(p, d);
    }
  }

  async function accion(fn) {
    try {
      await fn();
    } catch (e) {
      alert(e.message);
    }
    await cargar();
  }

  // ---- Nuevo pasivo ----
  const tipoNuevo = () => document.querySelector('input[name="pa-tipo"]:checked').value;
  function ajustarFormulario() {
    const prestamo = tipoNuevo() === "Prestamo";
    $("pa-campos-prestamo").hidden = !prestamo;
    $("pa-interes").required = $("pa-anios").required = prestamo;
    $("pa-nota").textContent = prestamo
      ? "La cuota se calcula sola y se añade cada mes desde la fecha de inicio (sistema francés)."
      : "Importe fijo, sin intereses ni cuotas. Lo das por terminado cuando se cancele.";
  }
  for (const r of document.querySelectorAll('input[name="pa-tipo"]')) r.addEventListener("change", ajustarFormulario);

  let editandoPasivo = null; // pasivo que se edita (null = se crea uno nuevo)
  function rellenarGrupos() {
    $("pa-grupo").replaceChildren(...(datos ? datos.grupos : []).map((g) => new Option(g.nombre, g.id)));
  }
  const coma = (n) => String(n).replace(".", ",");

  document.querySelector('[data-abrir="d-pasivo"]').addEventListener("click", () => {
    editandoPasivo = null;
    $("pa-titulo").textContent = "Nuevo pasivo";
    $("crear-pasivo").textContent = "Crear";
    for (const r of document.querySelectorAll('input[name="pa-tipo"]')) r.disabled = false;
    for (const c of ["pa-nombre", "pa-importe", "pa-interes", "pa-anios", "pa-porcentaje"]) $(c).value = "";
    $("pa-inicio").value = hoyISO();
    document.querySelector('input[name="pa-tipo"][value="Prestamo"]').checked = true;
    document.querySelector('input[name="pa-interes-tipo"][value="fijo"]').checked = true;
    rellenarGrupos();
    if (grupo !== "todos") $("pa-grupo").value = String(grupo);
    ajustarFormulario();
    error("error-pasivo", "");
  });

  // Editar: el mismo diálogo con los datos del pasivo (el tipo no se cambia)
  function abrirPasivo(p) {
    editandoPasivo = p;
    $("pa-titulo").textContent = "Editar pasivo";
    $("crear-pasivo").textContent = "Guardar";
    document.querySelector(`input[name="pa-tipo"][value="${p.tipo}"]`).checked = true;
    for (const r of document.querySelectorAll('input[name="pa-tipo"]')) r.disabled = true;
    $("pa-nombre").value = p.nombre;
    rellenarGrupos();
    $("pa-grupo").value = String(p.grupo_id);
    $("pa-importe").value = coma(p.importe);
    $("pa-inicio").value = p.fecha_inicio;
    if (p.tipo === "Prestamo") {
      $("pa-interes").value = coma(p.intereses_historial[0].interes);
      $("pa-anios").value = coma(p.plazo_meses / 12);
      $("pa-porcentaje").value = compartido(p) ? coma(p.porcentaje) : "";
      document.querySelector(`input[name="pa-interes-tipo"][value="${p.variable ? "variable" : "fijo"}"]`).checked = true;
    }
    ajustarFormulario();
    if (p.tipo === "Prestamo") $("pa-nota").textContent = "Al guardar se recalculan todas las cuotas. Las amortizaciones extraordinarias y los cambios de interés se conservan.";
    error("error-pasivo", "");
    $("d-pasivo").showModal();
  }

  $("crear-pasivo").addEventListener("click", async (e) => {
    e.preventDefault();
    if (!$("d-pasivo").querySelector("form").reportValidity()) return;
    const cuerpo = {
      tipo: tipoNuevo(),
      nombre: $("pa-nombre").value,
      grupo: Number($("pa-grupo").value),
      importe: $("pa-importe").value,
      fecha_inicio: $("pa-inicio").value,
    };
    if (cuerpo.tipo === "Prestamo") {
      cuerpo.interes = $("pa-interes").value;
      cuerpo.anios = $("pa-anios").value;
      cuerpo.porcentaje = $("pa-porcentaje").value;
      cuerpo.variable = document.querySelector('input[name="pa-interes-tipo"]:checked').value === "variable";
    }
    try {
      if (editandoPasivo) await enviar(`/api/pasivos/${editandoPasivo.id}`, "PUT", cuerpo);
      else await enviar("/api/pasivos", "POST", cuerpo);
      $("d-pasivo").close();
      await cargar();
    } catch (err) {
      error("error-pasivo", err.message);
    }
  });

  // ---- Extraordinaria y cambio de interés ----
  let actual = null;
  let editando = null; // amortización que se edita (null = se crea una nueva)
  function abrirExtra(p, mov) {
    actual = p;
    editando = mov || null;
    $("pa-extra-titulo").textContent = mov ? "Editar amortización" : "Amortización extraordinaria";
    $("pa-extra-ctx").textContent = `${p.nombre} · saldo ${importe(p.saldo)}`;
    $("pa-extra-fecha").value = mov ? mov.fecha : hoyISO();
    $("pa-extra-importe").value = mov ? String(mov.capital).replace(".", ",") : "";
    document.querySelector(`input[name="pa-extra-modo"][value="${mov && mov.modo === "cuota" ? "cuota" : "plazo"}"]`).checked = true;
    error("error-pa-extra", "");
    $("d-pa-extra").showModal();
  }
  $("guardar-pa-extra").addEventListener("click", async (e) => {
    e.preventDefault();
    if (!$("d-pa-extra").querySelector("form").reportValidity()) return;
    try {
      const cuerpo = {
        fecha: $("pa-extra-fecha").value,
        importe: $("pa-extra-importe").value,
        modo: document.querySelector('input[name="pa-extra-modo"]:checked').value,
      };
      if (editando) await enviar(`/api/pasivos/${actual.id}/movimientos/${editando.id}`, "PUT", cuerpo);
      else await enviar(`/api/pasivos/${actual.id}/extraordinaria`, "POST", cuerpo);
      $("d-pa-extra").close();
      await cargar();
    } catch (err) {
      error("error-pa-extra", err.message);
    }
  });
  function abrirInteres(p) {
    actual = p;
    $("pa-interes-ctx").textContent = `${p.nombre} · ahora ${interesFmt.format(p.interes)} %`;
    $("pa-interes-desde").value = hoyISO();
    $("pa-interes-nuevo").value = "";
    error("error-pa-interes", "");
    $("d-pa-interes").showModal();
  }
  $("guardar-pa-interes").addEventListener("click", async (e) => {
    e.preventDefault();
    if (!$("d-pa-interes").querySelector("form").reportValidity()) return;
    try {
      await enviar(`/api/pasivos/${actual.id}/interes`, "POST", {
        desde: $("pa-interes-desde").value,
        interes: $("pa-interes-nuevo").value,
      });
      $("d-pa-interes").close();
      await cargar();
    } catch (err) {
      error("error-pa-interes", err.message);
    }
  });

  async function abrirCuadro(p) {
    $("pa-cuadro-titulo").textContent = `Cuadro de amortización · ${p.nombre}`;
    $("pa-cuadro-resumen").textContent = "Cargando…";
    $("pa-cuadro-filas").replaceChildren();
    error("error-pa-cuadro", "");
    $("d-pa-cuadro").showModal();
    try {
      const c = await pedir(`/api/pasivos/${p.id}/cuadro`);
      $("pa-cuadro-resumen").textContent =
        `${c.filas.length} filas · capital ${importe(c.total_capital)} · intereses ${importe(c.total_intereses)} (cifras del banco; las cuotas ya pagadas en gris, las previstas en normal)`;
      const hoyFila = c.filas.findIndex((f) => !f.pagada);
      const filas = c.filas.map((f, i) => {
        const tr = el("tr", { className: `${f.pagada ? "pagada" : ""} ${f.tipo === "Extraordinaria" ? "extra" : ""}` },
          el("td", { textContent: f.numero ?? "Extra" }),
          el("td", { textContent: texto(f.fecha, dia) }),
          el("td", { textContent: importe(f.cuota) }),
          el("td", { textContent: importe(f.capital) }),
          el("td", { textContent: f.tipo === "Extraordinaria" ? "—" : importe(f.intereses) }),
          el("td", { textContent: importe(f.saldo) }));
        if (i === hoyFila) tr.id = "pa-cuadro-proxima";
        return tr;
      });
      $("pa-cuadro-filas").append(...filas);
      $("pa-cuadro-proxima")?.scrollIntoView({ block: "center" });
    } catch (e) {
      $("pa-cuadro-resumen").textContent = "";
      error("error-pa-cuadro", "No se pudo cargar el cuadro.");
    }
  }
  // ---- Ingresos mensuales (solo para el ratio cuota/ingresos) y exportación ----
  $("pa-ingresos").addEventListener("click", async () => {
    const actualTxt = datos && datos.ingresos_mensuales ? String(datos.ingresos_mensuales).replace(".", ",") : "";
    const v = prompt("Ingresos netos al mes (€). Déjalo vacío para quitarlos:", actualTxt);
    if (v === null) return;
    try {
      await enviar("/api/pasivos/ingresos", "PUT", { importe: v });
      await cargar();
    } catch (err) {
      alert(err.message);
    }
  });
  $("pa-exportar").addEventListener("click", () => {
    window.location.href = `/api/pasivos/exportar${grupo === "todos" ? "" : `?grupo=${grupo}`}`;
  });

  window.addEventListener("seccion", (e) => { if (e.detail === "pasivos") cargar(); });
  window.addEventListener("privacidad", () => { if (datos && !$("s-pasivos").hidden) pintar(); });
})();
