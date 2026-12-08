# Roadmap

Solo lo que falta, por prioridad. Lo ya hecho está en el [Backlog](#backlog-hecho) al final.

## Pendiente

| Prioridad | Tarea | Notas |
|---|---|---|
| **Alta** | WireGuard: revisión de la configuración | Comprobar CGNAT en el router (si lo hay, no entran conexiones); DNS dinámico si cambia la IP pública; `AllowedIPs` mínimos (`/32` por dispositivo) y una clave por dispositivo para poder revocar el móvil. |
| **Media** | Notificaciones por Telegram | Bot que solo envía hacia fuera (no abre puertos). Primer caso: estado del backup (OK / fallo) del cron de la 1:00. Restringir a un único `chat_id`; token en variable de entorno. |
| **Media** | Permisos y secretos | Permisos restrictivos (`600`) en la BD y en `data/secreto.key`; secretos fuera del repositorio. |
| **Baja** | Login: sesiones revocables y passkeys | Hoy la sesión es una cookie firmada (7 días); cambiar la contraseña las cierra todas. Passkeys (Face ID) exigen HTTPS, así que van con la PWA. |
| **Baja** | Resumen semanal/mensual y alertas de precio (Telegram) | Después del bot básico; el resumen sale de la pestaña Análisis. |
| **Baja** | Pasivos: cuadro de amortización completo | |
| **Baja** | Pasivos: ratios (deuda/activos, cuota sobre ingresos) | |
| **Baja** | Pasivos: exportar a CSV | |
| **Baja** | Análisis: TWR (rentabilidad ponderada por tiempo) | |
| **Baja** | PWA instalable en el móvil | Exige HTTPS: reverse proxy (Caddy) con CA local instalada en el móvil, o dominio propio con Let's Encrypt DNS-01 apuntando a la IP de la VPN. Antes de hacerlo, aclarar qué falla de la web. |
| **Baja** | App de escritorio / móvil nativa | Solo si hace falta uso sin conexión o notificaciones nativas. |
| **Pospuesto** | FIFO / cálculo fiscal | Hasta que se haga la declaración de impuestos (hoy coste medio). |
| **Descartado** | Cifrado de la BD en reposo | Poco beneficio en una Pi sin pantalla y mucha complejidad. |

## Backlog (hecho)

- **Análisis de la cartera por periodos:** pestaña Análisis con ganancia por mes/año, navegación Grupo → Tipo → Instrumento, desglose por instrumento al pulsar una barra y vista de flujo de cartera (aportado − vendido).
- **Login:** usuario y contraseña (hash scrypt con sal), cookie de sesión firmada `HttpOnly` + `SameSite=Strict` de 7 días, toda `/api/*` devuelve 401 sin sesión, límite de 5 intentos por IP con 5 minutos de espera (la pantalla muestra intentos restantes y cuenta atrás) y `crear_usuario.py` para crear el usuario o recuperar la contraseña desde la Pi. Desplegado y comprobado en la Pi (v1.4.0); `secreto.key` persiste en el volumen `data/`.
- **Backups cifrados:** AES-256-GCM antes de subir a Dropbox; copia tras crear/editar/borrar operaciones, solo con cambios, comprobación cada 2 minutos; recuperación desde Dropbox al arrancar.
- **Pasivos y deudas:** pestaña Pasivos con préstamos (cuota automática, interés fijo/variable, amortizaciones extraordinarias, % de deuda propia en hipotecas compartidas) y pignoraciones.
- **Patrimonio neto:** activos − deuda, botón y tarjeta de resumen en la pestaña Evolución.
- **Acceso solo desde la VPN:** `finanzas` comparte red con `wg-easy` (IP fija `FINANZAS_IP_VPN`) y no publica el puerto 8001; desde la LAN sin VPN la conexión se rechaza (comprobado).
- **Despliegue:** Docker en la Raspberry, puerto 8001, `FINANZAS_CLAVE` pasada al contenedor.
