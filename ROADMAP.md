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
- **Login en la app y sin exponerla a internet:** acceso solo por **WireGuard** (ya corre en la propia Pi). Lo único expuesto a internet es el puerto UDP de WireGuard; la app nunca.
  - La web hoy escucha en `0.0.0.0`: pasar a escuchar solo en la IP de la interfaz `wg0` (p. ej. `10.x.x.1`) y/o en `127.0.0.1`, o bien firewall (`ufw`/`nftables`) que solo permita el puerto de la app desde la subred de la VPN. Así tampoco queda accesible desde otros equipos de la LAN doméstica.
  - Login igualmente (defensa en profundidad: un dispositivo de la VPN comprometido no debería ver las finanzas sin credenciales).
  - Comprobar que el router no tenga CGNAT (si lo tiene, WireGuard no recibe conexiones entrantes); DNS dinámico si la IP pública cambia.
  - Peers con `AllowedIPs` mínimos (solo `/32` de cada dispositivo); una clave por dispositivo, para poder revocar el móvil si se pierde.
  - Telegram y Dropbox solo hacen conexiones salientes: no interfieren con la VPN.
- Permisos restrictivos en el archivo de BD; secretos fuera del repositorio.
- Cifrado de la BD en reposo: descartado por ahora (poco beneficio en una Pi sin pantalla y mucha complejidad).

## 4. Pasivos y deudas (futuro)

Hoy la app solo mide activos (inversiones). Para ver el patrimonio real habría que añadir lo que se debe.

- Nuevo tipo de elemento **pasivo**: hipoteca, préstamos, tarjeta de crédito, otras deudas, con saldo pendiente, tipo de interés, cuota y fecha de fin.
- **Patrimonio neto** = activos − pasivos, con su evolución en el tiempo (encaja en la pestaña Evolución).
- Registrar pagos de cuota separando capital e intereses; el capital amortizado reduce la deuda y los intereses cuentan como coste.
- Cuadro de amortización y proyección del saldo; ver el efecto de amortizaciones anticipadas.
- Ratios útiles: deuda / activos, cuota mensual sobre ingresos.
- Decidir al llegar: si las deudas viven en el mismo modelo de grupos/tipos con signo negativo o en tablas propias (previsiblemente lo segundo, porque su cálculo es distinto al de coste medio).

## 5. App personal (no web)

Prioridad baja. Antes de decidir, aclarar qué falla de la web.

- **PWA** (instalable en el móvil, pantalla completa) + WireGuard: cubre la mayoría de los casos con poco trabajo. Ojo: instalar una PWA exige **HTTPS** (contexto seguro); `http://10.x.x.1` por la VPN no vale. Opciones: reverse proxy (Caddy) en la Pi con certificado propio/CA local instalada en el móvil, o un dominio propio con certificado Let's Encrypt por DNS-01 apuntando a la IP de la VPN (sin exponer nada).
- App de escritorio (Tauri/Electron) o móvil nativa: implica mantener otro cliente; solo si hace falta uso sin conexión o notificaciones nativas.
