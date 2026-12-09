// Pantalla de acceso. Los scripts de la app solo se cargan una vez iniciada la sesión: así no
// piden datos (y no fallan con 401) antes de tiempo. Si la sesión caduca, la página se recarga.
(() => {
  const SCRIPTS = ["app.js", "operaciones.js", "aportacion.js", "analisis.js", "pasivos.js", "herramientas.js"];
  const nativo = window.fetch.bind(window);
  const $ = (id) => document.getElementById(id);

  window.fetch = async (...args) => {
    const r = await nativo(...args);
    if (r.status === 401 && !String(args[0]).startsWith("/api/login")) location.reload();
    return r;
  };

  // Intentos que quedan y, si hay bloqueo, cuenta atrás hasta poder reintentar
  let reloj = null;
  function mostrarLimite(l) {
    clearInterval(reloj);
    const info = $("login-info");
    if (!l) { info.hidden = true; return; }
    const bloquear = (si) => {
      $("login-entrar").disabled = si;
      $("login-usuario").disabled = si;
      $("login-password").disabled = si;
    };
    if (l.espera > 0) {
      const fin = Date.now() + l.espera * 1000;
      const pintar = () => {
        const s = Math.max(0, Math.ceil((fin - Date.now()) / 1000));
        if (s === 0) { // ya se puede volver a intentar
          clearInterval(reloj);
          info.hidden = true;
          bloquear(false);
          $("login-password").focus();
          return;
        }
        info.textContent = `Demasiados intentos. Podrás volver a intentarlo en ${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
      };
      bloquear(true);
      info.hidden = false;
      pintar();
      reloj = setInterval(pintar, 1000);
    } else if (l.restantes < l.maximo) {
      bloquear(false);
      info.textContent = l.restantes === 1 ? "Te queda 1 intento" : `Te quedan ${l.restantes} intentos`;
      info.hidden = false;
    } else {
      bloquear(false);
      info.hidden = true;
    }
  }

  function cargarApp() {
    document.body.classList.remove("login");
    for (const s of SCRIPTS) {
      const el = document.createElement("script");
      el.src = "/static/" + s;
      el.async = false; // se ejecutan en este orden
      document.body.append(el);
    }
  }

  async function arrancar() {
    let sesion = null;
    try {
      const r = await nativo("/api/sesion");
      if (r.ok) sesion = await r.json();
    } catch (e) { /* sin servidor: se deja que la app enseñe su error */ }
    if (!sesion) return cargarApp(); // servidor sin acceso activado (solo pruebas)
    if (sesion.autenticado) {
      $("salir").hidden = false;
      return cargarApp();
    }
    document.body.classList.add("login");
    mostrarLimite(sesion.limite);
    $("login-usuario").focus();
  }

  $("login").addEventListener("submit", async (e) => {
    e.preventDefault();
    const error = $("login-error");
    error.hidden = true;
    $("login-entrar").disabled = true;
    try {
      const r = await nativo("/api/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ usuario: $("login-usuario").value, password: $("login-password").value }),
      });
      if (r.ok) {
        $("login-password").value = "";
        $("salir").hidden = false;
        return cargarApp();
      }
      const cuerpo = await r.json().catch(() => ({}));
      error.textContent = r.status === 429 ? "" : cuerpo.error || "No se pudo iniciar sesión";
      error.hidden = r.status === 429;
      mostrarLimite(cuerpo.limite);
      if (!$("login-password").disabled) $("login-password").select();
    } catch (err) {
      error.textContent = "Sin conexión con el servidor";
      error.hidden = false;
    } finally {
      if (!reloj) $("login-entrar").disabled = false; // con bloqueo activo lo maneja mostrarLimite
    }
  });

  $("salir").addEventListener("click", async () => {
    await nativo("/api/logout", { method: "POST" });
    location.reload();
  });

  arrancar();
})();
