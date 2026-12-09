# Roadmap

Solo lo que falta, por prioridad. Lo ya hecho está en el [Backlog](#backlog-hecho) al final.

## Pendiente

| Prioridad | Tarea | Notas |
|---|---|---|
| **Alta** | WireGuard: revisión de la configuración | En standby hasta tener acceso a la Pi. Ya comprobado: IP fija de DIGI (sin CGNAT, sin DNS dinámico). Falta: un peer por dispositivo, `AllowedIPs` en `/32` en el servidor (`docker exec wg-easy wg show`), `AllowedIPs` mínimos en los clientes, prueba de revocación y prueba desde el móvil con datos. |
| **Media** | Notificaciones por Telegram: desplegar en la Pi | Código hecho y probado desde el PC (`telegram.py`; `backup.py subir` avisa de OK/fallo; sin configurar no hace nada). Falta en la Pi: crear el bot con @BotFather, poner `TELEGRAM_TOKEN` y `TELEGRAM_CHAT_ID` en `.env`, reconstruir el contenedor y probar con `sudo systemctl start finanzas-backup.service` (`python backup.py subir --forzar`). |
| **Media** | Backup: pasar el cron de la 1:00 a las 8:00 | Para que el aviso de Telegram no llegue de madrugada. En la Pi: `OnCalendar=*-*-* 08:00:00` en `/etc/systemd/system/finanzas-backup.timer`, luego `sudo systemctl daemon-reload && sudo systemctl restart finanzas-backup.timer` y `systemctl list-timers finanzas-backup.timer`. Actualizar también el README (dice «1:00»). Con `Persistent=true`, si la Pi estaba apagada, se ejecuta al arrancar. |
| **Media** | Pasivos: comprobar en el móvil | Cuadro de amortización, tarjetas deuda/activos y cuota/ingresos, «Ingresos mensuales» y los CSV solo están comprobados en el PC. Falta verlos en el móvil (diseño de las tarjetas y del cuadro, descarga de los CSV). |
| **Media** | Permisos y secretos | Repositorio revisado (sin secretos versionados, ni en el historial; `.gitignore` y `.dockerignore` correctos). Falta, en la Pi: `chmod 700 data`, `chmod 600` en la BD, `data/secreto.key` y `.env`, y comprobar que el contenedor arranca (corre como root, no debería dar problemas). |
| **Baja** | Login: sesiones revocables y passkeys | Hoy la sesión es una cookie firmada (7 días); cambiar la contraseña las cierra todas. Passkeys (Face ID) exigen HTTPS, así que van con la PWA. |
| **Media** | Resúmenes semanal y mensual por Telegram: desplegar en la Pi | Código hecho y probado (`resumen.py semanal`, domingos 20:00; `resumen.py mensual`, día 1 a las 20:00). Falta en la Pi: reconstruir la imagen (el `Dockerfile` ahora copia `resumen.py`), crear los dos pares `.service`/`.timer` (README, sección Telegram) y probar con `sudo systemctl start finanzas-resumen.service` y `finanzas-resumen-mensual.service`. Después, probar la pestaña Herramientas en la Pi (reconstruir también la imagen). |
| **Baja** | Alertas de precio (Telegram) | Fuera del resumen: avisar si un activo se mueve más de un umbral. |
| **Baja** | PWA instalable en el móvil | Exige HTTPS: reverse proxy (Caddy) con CA local instalada en el móvil, o dominio propio con Let's Encrypt DNS-01 apuntando a la IP de la VPN. Antes de hacerlo, aclarar qué falla de la web. |
| **Baja** | App de escritorio / móvil nativa | Solo si hace falta uso sin conexión o notificaciones nativas. |
| **Pospuesto** | FIFO / cálculo fiscal | Hasta que se haga la declaración de impuestos (hoy coste medio). |
| **Descartado** | Cifrado de la BD en reposo | Poco beneficio en una Pi sin pantalla y mucha complejidad. |
| **Descartado** | Análisis: TWR (rentabilidad ponderada por tiempo) | Probado: con aportaciones pequeñas y periodos mensuales sale casi igual que la rentabilidad actual. Retomar solo si hay aportaciones o retiradas grandes. |

## Backlog (hecho)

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
