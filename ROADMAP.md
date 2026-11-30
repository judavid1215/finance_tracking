# Roadmap

Ideas pendientes, en orden de prioridad sugerido.

## 1. Análisis de la cartera por periodos (meses / años) — hecho

Pestaña **Análisis**: ganancia por mes o año de toda la cartera, con navegación Grupo → Tipo → Instrumento (`analisis.py`, `GET /api/analisis`).

- Ganancia total = realizada (ventas con coste medio, comisión de red como pérdida) + variación de la no realizada. Rentabilidad = ganancia / (valor inicial + aportado).
- No hizo falta guardar snapshots: el histórico se reconstruye con los precios diarios.
- Pendiente: TWR (rentabilidad ponderada por tiempo); FIFO sigue pospuesto hasta el cálculo fiscal.

## 2. Notificaciones (bot de Telegram)

- Solo envía hacia fuera, no abre puertos; encaja con la Raspberry sin pantalla.
- Primer caso: **estado del backup** (OK / fallo) del cron de la 1:00.
- Después: resumen semanal o mensual (del punto 1) y alertas de precio.
- Restringir el bot a un único `chat_id`; token como secreto (variable de entorno).

## 3. Seguridad

Entorno: Raspberry Pi 5 doméstica. Prioridades:

- **Cifrar los backups antes de subirlos a Dropbox** (`age` o `gpg`). Mejor relación esfuerzo/efecto.
- **Login en la app y sin exponerla a internet:** acceso por Tailscale o WireGuard, sin abrir puertos.
- Permisos restrictivos en el archivo de BD; secretos fuera del repositorio.
- Cifrado de la BD en reposo: descartado por ahora (poco beneficio en una Pi sin pantalla y mucha complejidad).

## 4. App personal (no web)

Prioridad baja. Antes de decidir, aclarar qué falla de la web.

- **PWA** (instalable en el móvil, pantalla completa) + Tailscale: cubre la mayoría de los casos con poco trabajo.
- App de escritorio (Tauri/Electron) o móvil nativa: implica mantener otro cliente; solo si hace falta uso sin conexión o notificaciones nativas.
