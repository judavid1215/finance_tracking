# Finanzas

Seguimiento personal de inversiones. Python 3.12 + SQLite (módulo estándar `sqlite3`) + yfinance para los precios.

Qué hay (en `src/finanzas/`):

- `instrumentos.py`: añadir, borrar y consultar instrumentos.
- `compras.py` y `ventas.py`: operaciones de compra y venta, cada una con su comisión
  opcional (0 por defecto). La comisión va en la divisa del instrumento, igual que el precio.
- `posicion.py`: participaciones e invertido de un instrumento con coste medio ponderado
  (una venta quita participaciones al precio medio que había). No deja vender de más.
  La comisión de una compra encarece el coste (sube lo invertido y el precio medio); la de
  una venta no cambia la posición, solo se guarda.
- `precios.py`: guarda el precio de un instrumento por fecha (a mano o automático).
- `yahoo.py` y `quefondos.py`: descargan el precio actual (ver "De dónde salen los precios").
- `cartera.py`: resumen de lo que hay en cartera y su total en euros (`total`).
- `divisas.py`: tipos de cambio a euros desde Yahoo (`USDEUR=X`).
- `actualizacion.py`: consulta de una vez el precio de ahora de todo lo que tienes (al arrancar y
  periódicamente). Solo toca instrumentos con participaciones, sigue si uno falla, marca los
  precios con más de 5 días como antiguos, consulta el tipo de cambio de las divisas que uses y
  termina con un resumen. También baja el histórico diario de Yahoo: precios y tipos
  de cambio a euros. La primera vez desde la primera compra; después solo los días que faltan.
  El día de hoy no se guarda (su cierre puede estar a medias); entra completo en la siguiente.

## Grupos

Cada compra y venta pertenece a un grupo (`grupos.py`: Personal, Pension...), para poder tener el
mismo fondo con objetivos distintos. Un instrumento sigue siendo uno solo (un histórico de
precios) y su posición se calcula por grupo: no se puede vender de un grupo lo que solo tiene
otro. Sin indicar grupo se usa "Personal". La cartera da una fila por instrumento y grupo, el
reparto puede agruparse por grupo y los grupos se gestionan desde la web.
Las bases anteriores a los grupos no se migran: hay que borrarlas y volver a importar.

## Importar desde CSV (MyInvestor)

Desde la web se importa un CSV de **órdenes** de MyInvestor (`Fecha de la orden;ISIN;Importe estimado;Nº de participaciones;Estado`)
como un fondo (uno por fichero). También se importan Interactive Brokers (Flex Query), Bitvavo y el CSV exportado por la app.

- Cada orden `Finalizada` es una compra: fecha, participaciones y precio = importe / participaciones
  (comisión 0).
- Las órdenes `En curso` y `Rechazada` se ignoran (aún no tienen participaciones) y se cuentan en el resumen.

Todo o nada: un error en cualquier fila cancela la importación y se listan todos. Un
fondo que ya tiene compras en el grupo se rechaza.


## De dónde salen los precios

Cada instrumento puede tener un **ticker de Yahoo** (desde la web, o `ticker_yahoo` al
importar) que se usa en lugar del ISIN o ticker para buscar el precio actual y el histórico
Sirve cuando Yahoo no tiene datos con el ISIN, p. ej. `0P00009PQ4.F` para un
fondo. El identificador (ISIN) no cambia.

Ninguna fuente es una API oficial; el precio se descarga automáticamente al arrancar y cada pocos segundos.

Hay dos tipos de precio:

- **Histórico** (tabla `precios`): un cierre por instrumento y día. Lo rellena Yahoo
  (desde la primera compra) y, en los planes de pensiones, Quefondos (su
  valor liquidativo es oficial y diario). Es lo que se usará para ver la evolución en el tiempo.
- **En vivo**: el precio de Yahoo y el tipo de cambio del momento de la consulta (al arrancar y
  periódicamente). Se usan para calcular la cartera, pero solo viven en
  memoria mientras la aplicación está abierta: no se guardan en el histórico. Si no hay valor en
  vivo, se usa el último guardado.

| Tipo | Fuente | Se busca por |
|---|---|---|
| Fondo, ETF | [yfinance](https://github.com/ranaroussi/yfinance) (Yahoo Finance) | ISIN |
| Acción | yfinance | ticker (ej. `NVDA`) |
| Cripto | yfinance | ticker de Yahoo (ej. `BTC-EUR`), opcional |
| Plan de pensiones | [Quefondos](https://www.quefondos.com) (lee su web) | código DGS (ej. `N5396`) |

- **yfinance** es gratis y no oficial; Yahoo puede cambiar o limitar el acceso. Si Yahoo da el
  precio en otra divisa que la del instrumento (un ETF que cotiza en USD en esa bolsa), no se
  guarda y se avisa.
- **Histórico de un plan de pensiones**: Quefondos solo da el valor de hoy (su gráfico es mensual).
  Yahoo publica los planes con el código de Morningstar (MyInvestor Indexado Global PP =
  `0P0001LIG7.F`): ponlo como ticker de Yahoo del plan y el histórico diario se baja solo desde
  la primera compra (coincide con el valor oficial de Quefondos); el valor de cada día sigue
  entrando por Quefondos.
- **Quefondos** no tiene API: se lee el valor liquidativo de su página con una expresión
  regular. Si cambian la web, saldrá un error claro y habrá que ajustar `quefondos.py`.
- **Morningstar** (`morningstar.py`): para fondos y ETF con ISIN se consulta también el
  servicio público que usan sus fichas (sin clave) y se usa su precio si es de una fecha más
  reciente que el de Yahoo, que a veces va un día retrasado. Si una de las dos fuentes falla,
  se usa la otra. Es un servicio no documentado: si cambia, se sigue con Yahoo solo.
  Finect no tiene API documentada.
- Una cripto sin ticker no se actualiza sola: ponle su identificador desde la web.

No incluido todavía: cálculo de impuestos (en España las ventas se imputan por FIFO, se hará
cuando se aborde; ahí se restará la comisión de venta al ingreso), traspasos entre fondos ni
operaciones de cambio de divisa.

## Total en euros

El total de la cartera en euros. Convierte con el tipo de cambio del
momento (se consulta al arrancar y periódicamente; si no hay, el último guardado), tanto el
valor como lo invertido: lo invertido en
dólares se ve a lo que vale hoy el dólar, no a lo que valía al comprar, así que la ganancia
incluye el efecto de la divisa solo desde hoy. Lo que no tenga precio, o tipo de cambio si no
está en euros, no cuenta en el total y se lista aparte.

## Reparto en porcentaje

El reparto muestra qué porcentaje del valor en euros pesa cada grupo, agrupado por instrumento,
tipo (fondo, ETF, acción...) o divisa del instrumento. Usa los mismos criterios que el total: lo
que no tenga precio o tipo de cambio no cuenta (se lista aparte) y los porcentajes suman 100
sobre lo valorado. En código: `cartera.reparto(conn, por)`.

Las bases creadas antes de existir las comisiones se actualizan solas al conectar (la columna
`comision` se añade y las filas antiguas quedan a 0).

## Probar

```powershell
python -m venv .venv
.\.venv\Scripts\pip install pytest ruff yfinance
.\.venv\Scripts\python -m pytest -v
```

## Web para el móvil

Interfaz para ver la evolución desde el móvil (con acceso por usuario y contraseña, ver más abajo): `python servir.py [puerto]` y abrir
`http://<ip-de-la-raspberry>:8001` (puerto 8001 por defecto). Necesita `flask` (`pip install flask`).

- `periodos.py`: recorta la serie diaria a 1S, 1M, 1A, YTD o Máx. La ganancia y la rentabilidad
  son *del periodo* (se descuenta la ganancia que ya había al empezar, así que aportar dinero no
  cuenta como ganancia). La rentabilidad es una aproximación sencilla; la ponderada por tiempo
  (TWR) queda pendiente.
- `evolucion.serie()` y `evolucion.aportaciones()` (las compras en euros) admiten `grupo_id` y/o
  `instrumento_id`. En las vistas de valor y de rentabilidad, cada día con compras lleva un círculo relleno sobre la línea
  (una compra en festivo se marca en el siguiente día con precio).
- El botón de la esquina cambia el tema: automático (el del sistema), claro u oscuro.
- `web/app.py`: API (`/api/opciones`, `/api/evolucion`) y página en `web/static/`
  (Chart.js se carga desde un CDN: el móvil necesita internet para dibujar el gráfico).
- Escucha en toda la red local y no tiene contraseña: no la expongas a internet (fuera de casa,
  usa algo como Tailscale).

### Acceso con usuario y contraseña

La web pide usuario y contraseña (defensa en profundidad además de la VPN). Antes del primer uso hay
que crear el usuario; hasta entonces nadie puede entrar (`servir.py` lo avisa al arrancar):

```powershell
python crear_usuario.py [usuario]
```

En la Raspberry (Docker): `docker compose exec finanzas python crear_usuario.py`.

- **Contraseña:** mínimo 12 caracteres. Solo se guarda su hash (scrypt con sal), nunca ella.
- **Recuperarla o cambiarla:** vuelve a ejecutar `crear_usuario.py` con el mismo usuario (hace falta
  acceso a la máquina). Cambiarla cierra todas las sesiones abiertas.
- **Sesión:** cookie firmada (`HttpOnly`, `SameSite=Strict`) de 7 días desde el inicio de sesión,
  sin renovarse con el uso. El botón ⏻ de la cabecera la cierra.
- **Intentos:** tras 5 fallos desde la misma IP se bloquea 5 minutos; la pantalla muestra los intentos
  que quedan y la cuenta atrás. El contador está en memoria: reiniciar el servidor lo borra.
- **Secreto de las cookies:** cadena aleatoria que firma la sesión. Se crea sola en
  `data/secreto.key` (fuera del repositorio) o se da con la variable `FINANZAS_SECRETO`. Si cambia
  o se borra, solo se cierran las sesiones. En Docker vive en el volumen `data/`, así que sobrevive
  a los reinicios.
- Todo `/api/*` devuelve 401 sin sesión; `/` y `/static` son públicos (solo contienen código).
- El usuario va dentro de la base de datos, así que también viaja en las copias cifradas de Dropbox.
  Esas copias solo se disparan con compras o ventas nuevas: tras cambiar la contraseña, una
  restauración antigua devolvería la anterior.

### Acceso solo desde la VPN (Raspberry)

IP de la Raspberry Pi en la LAN: `192.168.50.136` (para SSH; no es la `FINANZAS_IP_VPN`).

`docker-compose.yml` no publica ningún puerto. Hay dos contenedores: `caddy` (HTTPS) se une a la red de
`wg-easy` (`wg-easy_default`) con una IP fija, y `finanzas` queda en una red interna a la que solo llega
Caddy. Solo se entra desde un cliente WireGuard.

1. Mira la subred: `docker network inspect wg-easy_default --format '{{(index .IPAM.Config 0).Subnet}}'`
2. Elige una IP libre de esa subred (no la `.1` ni la de `wg-easy`; por ejemplo la `.50`) y
   ponla en el `.env` de esta carpeta: `FINANZAS_IP_VPN=172.x.0.50`
3. `docker compose up -d --build`
4. Desde el móvil, con la VPN activa: `https://172.x.0.50`. Sin VPN, desde la LAN, no debe abrir.

### PWA (icono en el móvil, sin barra de Safari) con la CA de Caddy

La web es instalable (manifest + service worker + iconos), pero el navegador solo lo permite con HTTPS.
Caddy genera su propia CA y firma el certificado de la IP; solo hay que fiarse de ella una vez por
dispositivo (el certificado raíz dura unos 10 años; los del sitio los renueva Caddy solo).

**iPhone** (con la VPN activa):
1. En Safari abre `https://172.x.0.50/ca.crt` (avisará de que no es seguro: continúa) y permite la descarga del perfil.
2. Ajustes → General → VPN y gestión de dispositivos → instala el perfil descargado.
3. Ajustes → General → Información → Ajustes de certificados de confianza → activa la CA de Caddy.
4. Abre `https://172.x.0.50` (ya sin aviso) → Compartir → «Añadir a pantalla de inicio».

**Importante:** la CA vive en `caddy_data/` (con su clave privada; no se sube a git). Si se pierde,
Caddy crea otra y hay que repetir los pasos 1-3 en cada dispositivo. Por eso `finanzas` la respalda
sola en Dropbox, **cifrada** con `FINANZAS_CLAVE` (`caddy-ca.tar.enc`, un solo fichero que se
sobrescribe; solo se sube cuando cambia, es decir, casi nunca), junto con la copia de la base
(`FINANZAS_CA_DIR` apunta a la carpeta, montada en solo lectura). Para recuperarla en una Pi nueva,
con Caddy parado y la misma `FINANZAS_CLAVE` en el `.env`:

```
docker compose stop caddy
docker compose run --rm -v ./caddy_data/caddy/pki/authorities/local:/restaurar finanzas python backup.py restaurar-ca /restaurar
docker compose up -d
```

El service worker solo guarda la interfaz (HTML, JS, CSS, iconos) y nunca `/api/*`, así que no queda
ninguna cifra en el móvil. Sin VPN la app abre la pantalla pero no carga datos. Los iconos se regeneran
con `python generar_iconos.py`. Si un día compras un dominio, solo cambia el `Caddyfile` (ver ROADMAP).

Detalles: `wg-easy` enmascara el tráfico de los clientes, así que `finanzas` ve a todos con la misma IP
(el límite de intentos es común a todos tus dispositivos). Si los clientes WireGuard solo tienen la
subred de la VPN en `AllowedIPs`, añade también la de Docker. `docker compose` falla si la red
`wg-easy_default` no existe (levanta antes `wg-easy`). Opcional: un registro DNS local en Pi-hole
(`finanzas.lan` → esa IP) para no escribir la IP.

## Copia de seguridad en Dropbox

`backup.py` sube la base a Dropbox (API HTTP, solo librería estándar: no hay nada que instalar).
La copia se hace con la API de copia de SQLite, así que es correcta aunque la web esté escribiendo;
se comprueba su integridad antes de subirla, se nombra `finanzas-AAAAMMDD-HHMMSS.sqlite3` (UTC) y se
conservan las últimas 30 (`--conservar N`).

**Solo sube si hay una compra o venta nueva.** Compara un resumen de tus compras y ventas
(nuevas, editadas o borradas) con el de la última copia subida, guardado en
`data/finanzas.sqlite3.huella`. Nada más dispara una copia (precios, grupos, préstamos...), aunque
cuando se sube, la copia lleva toda la base. `--forzar` sube igualmente. La web lo comprueba cada
2 minutos (`INTERVALO_COPIA` en `servir.py`).

**Cuándo se hace la copia:** justo después de importar un CSV (`servir.py`, en segundo plano:
no retrasa la importación; si Dropbox no está configurado o no hay red, lo cuenta en la consola
y sigue) y una vez al día con una tarea programada.

```
python backup.py autorizar          # una sola vez
python backup.py subir
python backup.py listar
python backup.py restaurar [nombre] # con la web parada; por defecto la más reciente
```

**Autorización (una vez, sirve en la Raspberry sin pantalla):**

1. En <https://www.dropbox.com/developers/apps> crea una app: *Scoped access* → **App folder**.
   Así el token solo ve su carpeta (`Aplicaciones/<nombre>`), no el resto de tu Dropbox.
2. En *Permissions* marca `files.metadata.read`, `files.content.read` y `files.content.write`, y
   pulsa *Submit*. Hazlo antes de autorizar: los permisos se fijan en el token.
3. `python backup.py autorizar`: pega el *App key*, abre el enlace en el móvil u ordenador, acepta
   y pega el código. Usa PKCE, así que no hace falta la *App secret*.
4. Se guardan `DROPBOX_APP_KEY` y `DROPBOX_REFRESH_TOKEN` en el `.env` de la raíz del proyecto
   (permisos 600 en Linux; `.env` no entra en git). Si ya tienes el App key en el `.env`, no lo
   pide. Quien tenga ese fichero puede escribir en esa carpeta de Dropbox: no lo copies a sitios
   compartidos. En la Pi basta con copiar el `.env` (o autorizar allí).

**Programarlo en el PC (Windows).** Tarea diaria a las 21:00; si el PC estaba apagado, se hace
al encender. Se crea una vez, en PowerShell:

```powershell
$accion = New-ScheduledTaskAction -Execute (Get-Command python).Source -Argument "backup.py subir" -WorkingDirectory "C:\finance_tracking"
$ajustes = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName "Finanzas backup" -Action $accion -Trigger (New-ScheduledTaskTrigger -Daily -At "21:00") -Settings $ajustes
```

Ver el resultado: `Get-ScheduledTaskInfo "Finanzas backup"` (0 = bien). Quitarla:
`Unregister-ScheduledTask "Finanzas backup" -Confirm:$false`.

**Programarlo en la Raspberry (systemd, una copia diaria a las 8:00).** La web corre en Docker
(contenedor `finanzas`, accesible solo desde la VPN en `https://<FINANZAS_IP_VPN>` a través de Caddy), así que la copia se lanza
dentro del contenedor, que ya tiene las claves de Dropbox. La hora es la de la Pi
(`timedatectl` para comprobarla; `sudo timedatectl set-timezone Europe/Madrid` si hace falta).

```ini
# /etc/systemd/system/finanzas-backup.service
[Unit]
Description=Copia de seguridad de Finanzas en Dropbox
After=docker.service network-online.target
Wants=network-online.target

[Service]
Type=oneshot
ExecStart=/usr/bin/docker exec finanzas python backup.py subir
```

```ini
# /etc/systemd/system/finanzas-backup.timer
[Unit]
Description=Copia diaria de Finanzas

[Timer]
OnCalendar=*-*-* 08:00:00
Persistent=true    # si estaba apagada a esa hora, la hace al arrancar

[Install]
WantedBy=timers.target
```

```
sudo systemctl daemon-reload
sudo systemctl enable --now finanzas-backup.timer
sudo systemctl start finanzas-backup.service    # prueba manual
systemctl list-timers finanzas-backup.timer     # próxima ejecución
journalctl -u finanzas-backup.service -n 20     # ver el resultado
```

Si falla, el servicio termina con error y queda en `journalctl` / `systemctl --failed`.
**Recuperación automática.** Al arrancar, `servir.py` mira si la base falta o está vacía (sin
instrumentos, compras ni ventas) y, si es así, restaura sola la última copia de Dropbox. Por eso,
tras cambiar de Raspberry o perder la base, basta con instalar, copiar el `.env` y arrancar. Nunca
toca una base con datos, ni se activa con `FINANZAS_DB` (bases de prueba). Si no hay red, no hay
copias o Dropbox no está configurado, arranca vacía como siempre y lo reintenta en el siguiente
arranque. Una base vacía que sustituye se guarda como `<base>.antes-de-restaurar`.

**Aviso por Telegram (opcional).** Si defines `TELEGRAM_TOKEN` (bot creado con @BotFather) y
`TELEGRAM_CHAT_ID` (tu chat) en `.env`, `python backup.py subir` envía «Backup OK» o «Backup FALLIDO».
Solo hace peticiones salientes y solo escribe a ese chat; sin esas variables no hace nada y un fallo
de Telegram nunca rompe el backup.

**Resumen diario, semanal y mensual por Telegram.** `python resumen.py semanal` envía al chat el patrimonio, la ganancia
de los últimos 7 días (con su rentabilidad, mismos criterios que la pestaña Análisis), lo aportado, el
valor de cada grupo y el activo que mejor ha funcionado (por rentabilidad).
Usa los precios guardados, sin consultar la red (la web los refresca sola). Con `--imprimir` solo lo
muestra, sin enviarlo. En la Raspberry, cada domingo a las 20:00, con otro par de unidades systemd:

```ini
# /etc/systemd/system/finanzas-resumen.service
[Unit]
Description=Resumen semanal de Finanzas por Telegram
After=docker.service network-online.target
Wants=network-online.target

[Service]
Type=oneshot
ExecStart=/usr/bin/docker exec finanzas python resumen.py semanal
```

```ini
# /etc/systemd/system/finanzas-resumen.timer
[Unit]
Description=Resumen semanal de Finanzas (domingos 20:00)

[Timer]
OnCalendar=Sun *-*-* 20:00:00
Persistent=true

[Install]
WantedBy=timers.target
```

```
sudo systemctl daemon-reload
sudo systemctl enable --now finanzas-resumen.timer
sudo systemctl start finanzas-resumen.service    # prueba manual
```

**Resumen «mensual».** `python resumen.py mensual` resume los **últimos 30 días** (no el mes
natural): mismo contenido y mismo patrimonio que el semanal, porque los dos terminan hoy. El
nombre del comando se conserva por los timers; el mensaje dice «últimos 30 días» con sus fechas.
Programado el día 1 a las 20:00 (cámbialo en `OnCalendar` si prefieres otro día) con otro par de
unidades:

```ini
# /etc/systemd/system/finanzas-resumen-mensual.service
[Unit]
Description=Resumen mensual de Finanzas por Telegram
After=docker.service network-online.target
Wants=network-online.target

[Service]
Type=oneshot
ExecStart=/usr/bin/docker exec finanzas python resumen.py mensual
```

```ini
# /etc/systemd/system/finanzas-resumen-mensual.timer
[Unit]
Description=Resumen mensual de Finanzas (día 1, 20:00)

[Timer]
OnCalendar=*-*-01 20:00:00
Persistent=true

[Install]
WantedBy=timers.target
```

```
sudo systemctl daemon-reload
sudo systemctl enable --now finanzas-resumen-mensual.timer
sudo systemctl start finanzas-resumen-mensual.service    # prueba manual
```

**Resumen «diario».** `python resumen.py diario` resume solo hoy (el cambio desde el cierre de ayer):
mismo formato que los otros. Programado cada día a las 20:00 con otro par de unidades:

```ini
# /etc/systemd/system/finanzas-resumen-diario.service
[Unit]
Description=Resumen diario de Finanzas por Telegram
After=docker.service network-online.target
Wants=network-online.target

[Service]
Type=oneshot
ExecStart=/usr/bin/docker exec finanzas python resumen.py diario
```

```ini
# /etc/systemd/system/finanzas-resumen-diario.timer
[Unit]
Description=Resumen diario de Finanzas (cada día 20:00)

[Timer]
OnCalendar=*-*-* 20:00:00
Persistent=true

[Install]
WantedBy=timers.target
```

```
sudo systemctl daemon-reload
sudo systemctl enable --now finanzas-resumen-diario.timer
sudo systemctl start finanzas-resumen-diario.service    # prueba manual
```

**Pestaña Herramientas (acciones a demanda).** Además de los temporizadores, la web tiene una
pestaña con cuatro botones: «Hoy», «Últimos 7 días» y «Últimos 30 días» (el resumen por Telegram, con una
espera de 10 s entre envíos iguales) y «Hacer copia ahora» (sube a Dropbox aunque no haya cambios;
no existe si el servidor arranca con `FINANZAS_DB`).

**Desarrollar en el PC con la base real.** Pulsa «Hacer copia ahora» en la web de la Pi, borra la
carpeta `data/` del PC y arranca `servir.py`: al ver la base vacía recupera esa última copia de
Dropbox. Ojo: ese servidor del PC también sube copias a Dropbox cuando cambias datos, y la poda
(`CONSERVAR`) puede desplazar las de la Pi; si vas a tocar datos de prueba, arranca con una base
aparte: `$env:FINANZAS_DB = "C:/finance_tracking/data/desarrollo.sqlite3"; python servir.py 8001`
(con `FINANZAS_DB` no recupera ni sube nada).

Restaurar a mano una copia concreta (con la web parada): `python backup.py listar` y
`python backup.py restaurar <nombre>`. Conviene probarlo una vez de verdad.
### Cifrado de las copias

Las copias se cifran (AES-256-GCM, clave derivada con scrypt; librería `cryptography`) **antes**
de subirlas: Dropbox solo ve ficheros `finanzas-AAAAMMDD-HHMMSS.sqlite3.enc`. Sin `FINANZAS_CLAVE`
no se sube nada.

```powershell
python backup.py clave                       # genera la clave; pégala en .env como FINANZAS_CLAVE=...
python backup.py descifrar copia.sqlite3.enc [salida]  # abre una copia cifrada para leerla (SQLite en claro)
```

`restaurar` descifra solo, y con clave incorrecta no toca la base. Las copias antiguas (en claro)
se siguen pudiendo listar y restaurar. **Guarda la clave también fuera de la Pi** (gestor de
contraseñas): si se pierde, las copias no se pueden recuperar. La base de trabajo en el disco de
la Pi sigue en claro (la app la necesita abierta); se protege con permisos y WireGuard.

