# Roadmap

Solo lo que falta, por prioridad. Lo ya hecho está en el [Backlog](#backlog-hecho) al final.

## Pendiente

| Prioridad | Tarea | Notas |
|---|---|---|
| **Alta** | WireGuard: revisión de la configuración | En standby hasta tener acceso a la Pi. Ya comprobado: IP fija de DIGI (sin CGNAT, sin DNS dinámico). Falta: un peer por dispositivo, `AllowedIPs` en `/32` en el servidor (`docker exec wg-easy wg show`), `AllowedIPs` mínimos en los clientes, prueba de revocación y prueba desde el móvil con datos. |
| **Baja** | Login: sesiones revocables y passkeys | Hoy la sesión es una cookie firmada (7 días); cambiar la contraseña las cierra todas. Passkeys (Face ID) exigen HTTPS y un dominio propio. |
| **Baja** | Alertas de precio (Telegram) | Fuera del resumen: avisar si un activo se mueve más de un umbral. |
| **Media** | PWA: desplegar y probar en la Pi | Código listo (manifest, iconos, service worker, Caddy con CA local), sin probar: aquí no hay Docker. Falta: `docker compose up -d --build`, instalar la CA en el iPhone (README, sección PWA), comprobar que se instala y que el login funciona con la cookie solo-HTTPS. Si Caddy no arranca con IP sin SNI o el perfil `.crt` no se instala, revisar `Caddyfile`. Copia de `caddy_data/` en las copias de la Pi. |
| **Baja** | PWA: dominio propio | Solo si molesta la CA local o se quieren passkeys (WebAuthn pide un nombre, no una IP): Let's Encrypt DNS-01 con Cloudflare; cambia solo el `Caddyfile`. |
| **Baja** | App de escritorio / móvil nativa | Solo si hace falta uso sin conexión o notificaciones nativas. |
| **Pospuesto** | FIFO / cálculo fiscal | Hasta que se haga la declaración de impuestos (hoy coste medio). |
| **Descartado** | Cifrado de la BD en reposo | Poco beneficio en una Pi sin pantalla y mucha complejidad. |
| **Descartado** | Análisis: TWR (rentabilidad ponderada por tiempo) | Probado: con aportaciones pequeñas y periodos mensuales sale casi igual que la rentabilidad actual. Retomar solo si hay aportaciones o retiradas grandes. |

## Backlog (hecho)

- **PWA (código):** `manifest.webmanifest`, iconos (`generar_iconos.py`), `sw.js` (red primero, nunca toca `/api/*`), `pwa.js`; cookie de sesión solo-HTTPS y IP del cliente desde Caddy con `FINANZAS_PROXY=1`; `Caddyfile` con CA local y `/ca.crt` para instalarla; `finanzas` en red interna. Probado con tests (`tests/test_pwa.py`), pendiente de la Pi.

- **Desplegado y comprobado en la Pi (v1.5.0-rc1):** Telegram (aviso de backup OK), timers de resumen semanal (domingos 20:00) y mensual (día 1, 20:00), backup diario a las 8:00, pestaña Herramientas y permisos (`data` 700; BD, `secreto.key` y `.env` 600).
- **Comprobado en el móvil:** Pasivos (cuadro, ratios, ingresos mensuales, CSV), pestaña Herramientas y menú ☰.
- **Pestaña Herramientas:** enviar el resumen de los últimos 7 o 30 días por Telegram, hacer una copia a Dropbox (para recuperarla en el PC al desarrollar) cuando quieras, desde la web.
- **Resúmenes semanal y mensual (código):** `resumen.py semanal` / `mensual` (últimos 7 y 30 días: patrimonio, ganancia, aportado, valor por grupo, mejor activo por rentabilidad); `--imprimir` para verlo sin enviar. Probado con tests y con la base local.
- **Telegram (código):** `telegram.py`, solo salientes, un único `chat_id`, token en el entorno; `backup.py subir` avisa de OK y de fallo; sin configurar no hace nada y un fallo de Telegram no rompe el backup. Probado desde el PC.
- **Análisis de la cartera por periodos:** pestaña Análisis con ganancia por mes/año, navegación Grupo → Tipo → Instrumento, desglose por instrumento al pulsar una barra y vista de flujo de cartera (aportado − vendido).
- **Login:** usuario y contraseña (hash scrypt con sal), cookie de sesión firmada `HttpOnly` + `SameSite=Strict` de 7 días, toda `/api/*` devuelve 401 sin sesión, límite de 5 intentos por IP con 5 minutos de espera (la pantalla muestra intentos restantes y cuenta atrás) y `crear_usuario.py` para crear el usuario o recuperar la contraseña desde la Pi. Desplegado y comprobado en la Pi (v1.4.0); `secreto.key` persiste en el volumen `data/`.
- **Backups cifrados:** AES-256-GCM antes de subir a Dropbox; copia tras crear/editar/borrar operaciones, solo con cambios, comprobación cada 2 minutos; recuperación desde Dropbox al arrancar.
- **Pasivos y deudas:** pestaña Pasivos con préstamos (cuota automática, interés fijo/variable, amortizaciones extraordinarias, % de deuda propia en hipotecas compartidas) y pignoraciones.
- **Pasivos: cuadro de amortización:** botón «Cuadro» en cada préstamo con todas las cuotas (pagadas y previstas), extraordinarias y saldo tras cada fila.
- **Pasivos: ratios y CSV:** tarjetas deuda/activos (por grupo) y cuota/ingresos (en «Todos», con los ingresos mensuales que indica el usuario en el botón «Ingresos mensuales»); «Exportar CSV» con un pasivo por fila y «Exportar amortización» con el cuadro de cada préstamo.
- **Patrimonio neto:** activos − deuda, botón y tarjeta de resumen en la pestaña Evolución.
- **Acceso solo desde la VPN:** `finanzas` comparte red con `wg-easy` (IP fija `FINANZAS_IP_VPN`) y no publica el puerto 8001; desde la LAN sin VPN la conexión se rechaza (comprobado).
- **Despliegue:** Docker en la Raspberry, puerto 8001, `FINANZAS_CLAVE` pasada al contenedor.
