// Service worker mínimo: guarda la interfaz (HTML, JS, CSS, iconos) para abrir rápido y, si la
// red falla, enseñar al menos la pantalla. NUNCA toca /api/*: los datos financieros siempre
// vienen del servidor (la app no guarda cifras en el móvil).
// Estrategia «red primero»: con red se sirve siempre lo último desplegado; la caché es solo el
// respaldo. Para forzar que se renueve la caché, cambia VERSION.
const VERSION = "v1";
const CACHE = "finanzas-" + VERSION;

self.addEventListener("install", () => self.skipWaiting());

self.addEventListener("activate", (evento) => {
  evento.waitUntil(
    caches
      .keys()
      .then((claves) => Promise.all(claves.filter((c) => c !== CACHE).map((c) => caches.delete(c))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (evento) => {
  const peticion = evento.request;
  const url = new URL(peticion.url);
  if (peticion.method !== "GET" || url.origin !== self.location.origin) return;
  if (url.pathname.startsWith("/api/")) return; // sin tocar: pasa directo a la red
  evento.respondWith(
    fetch(peticion)
      .then((resp) => {
        if (resp.ok) {
          const copia = resp.clone();
          caches.open(CACHE).then((c) => c.put(peticion, copia));
        }
        return resp;
      })
      .catch(() => caches.match(peticion).then((r) => r || caches.match("/")))
  );
});
