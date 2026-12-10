// Pestaña Herramientas: enviar el resumen por Telegram, copia a Dropbox y descarga de la base.
(() => {
  const $ = (id) => document.getElementById(id);

  // Estas rutas responden {"error": mensaje}; si llegara otra cosa (p. ej. una página HTML), se
  // enseña el texto sin etiquetas.
  async function mensajeDeError(r) {
    const texto = await r.text();
    try { return JSON.parse(texto).error || r.statusText; } catch (e) { /* no era JSON */ }
    return texto.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim() || r.statusText;
  }

  function estado(id, texto, ok) {
    const p = $(id);
    p.textContent = texto;
    p.classList.toggle("error", !ok);
    p.hidden = false;
  }

  // Un POST con el botón bloqueado mientras espera. `hecho(json)` devuelve el texto de éxito.
  async function lanzar(boton, url, id, esperando, hecho) {
    boton.disabled = true;
    estado(id, esperando, true);
    try {
      const r = await fetch(url, { method: "POST" });
      if (!r.ok) throw new Error(await mensajeDeError(r));
      estado(id, hecho(await r.json()), true);
    } catch (e) {
      estado(id, "No se pudo: " + e.message, false);
    } finally {
      boton.disabled = false;
    }
  }

  for (const b of document.querySelectorAll("[data-resumen]")) {
    b.addEventListener("click", () =>
      lanzar(b, "/api/herramientas/resumen/" + b.dataset.resumen, "he-resumen", "Enviando…",
        () => "Enviado a Telegram ✓"));
  }

  $("he-copia").addEventListener("click", () =>
    lanzar($("he-copia"), "/api/herramientas/copia", "he-copia-estado", "Subiendo a Dropbox…",
      (r) => `Copia subida: ${r.nombre} (${Math.round(r.tamano / 1024)} KiB) ✓`));

  // Versión que está corriendo (la sesión ya está iniciada cuando se ve esta pestaña).
  fetch("/api/estado").then((r) => (r.ok ? r.json() : null)).then((d) => {
    if (d && d.version) $("he-version").textContent = "Versión v" + d.version;
  }).catch(() => {});
})();
