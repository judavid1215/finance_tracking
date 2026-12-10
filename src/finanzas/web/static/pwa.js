// Registra el service worker (solo con HTTPS o en localhost: sin eso el navegador lo ignora).
if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  });
}
