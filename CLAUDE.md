# CLAUDE.md — access-core

Contexto para Claude Code. Léelo antes de trabajar en este repositorio.

## El dueño y cómo trabajar con él

- Habla español: responde en español, y toda la interfaz y los mensajes de error van en español.
- Es el dueño del hardware y del proyecto. Prueba en la placa real y reporta lo que ve.
- Prefiere acción y respuestas concisas. Si repite una petición sin contestar preguntas, avanza con decisiones razonables y dilas en una línea.
- Proceso con skills de superpowers:
  1. brainstorming → diseño en `docs/superpowers/specs/`;
  2. writing-plans → plan en `docs/superpowers/plans/`;
  3. implementación con subagent-driven-development (revisor por tarea y revisión final).
- **Git:** las funcionalidades nuevas se desarrollan en la rama `develop`. Ni Claude ni sus subagentes hacen commits ni merges: dejan los cambios sin confirmar y el dueño los confirma y fusiona.
- En los diseños, las decisiones que no tomó el dueño se marcan **[decisión de Claude]**.
- Para la interfaz se usan las skills `frontend-design` y `vercel-react-best-practices`; para SQLite, `sqlite-database-expert`.

## Qué es

Control de acceso para fraccionamientos:
- una placa propia con **ATmega328P** (TQFP) lee 4 lectores Wiegand (tarjeta y teclado PIN), RF 433 MHz y 2 botones de salida, y acciona 4 relevadores;
- una **Raspberry Pi 3B** u **Orange Pi PC (H3)** recibe los eventos por UART, decide con su base SQLite y ordena abrir.

| Carpeta | Contenido |
|---|---|
| `firmware/Firmware-Control-Acceso/` | Firmware (Arduino Uno). Librería rc-switch 2.6.4; `Wiegand34` va junto al sketch |
| `panel/` | Software de la placa: daemon UART + web local. Ver `panel/README.md` |
| `tools/tkinter/` | Administrador y simulador Tkinter (anteriores al panel web) |
| `docs/protocolo/` | Protocolo UART v2.3 |
| `docs/superpowers/` | Diseños y planes |
| `cloud/` | (aún no existe) plataforma en la nube |

## Hardware (mapa de pines del ATmega)

- **D2 (INT0):** receptor RF 433 MHz (RCSwitch), con filtro de repetición de 3 s.
- **Lectores Wiegand 1–4 (D0/D1):** D3/D4, D5/D6, D7/D8 y D9/D10.
- **D11 y D12 (entradas IN1/IN2):** configurables desde la EEPROM como botón de salida (pulso y antirrebote ajustables; por omisión botón, 3000 ms y 50 ms; pull-up interno, al leer LOW abren la salida fija y avisan con `0x12`) o como sensor de presencia (LOW = presencia, reportada con `0x14`) que condiciona una salida (tarjeta, PIN, QR, RF, remota y llamada; "Probar" no). Sin `0x14` en 15 s el estado caduca a "sin presencia".
- **Relevadores 1–4:** A0–A3 (PC0–PC3) a través de un **ULN2803**, así que se activan en **HIGH**.
- **D13:** LED piloto de la placa: dos destellos cortos (80 ms, separados 150 ms) cada 3 s mientras el firmware corre; si se queda fijo, el firmware se colgó. Al reiniciar, el bootloader también lo hace parpadear.
- **Libres:** A4 y A5.
- **SIM808 (apertura por llamada):** módulo GSM conectado a la SBC, no al ATmega (`GSM_PORT`, 9600 baudios; vacía = apagado). Fuente propia de 3.4–4.4 V con picos de 2 A y capacitor ≥ 1000 µF, tierra común con la SBC y conversión de nivel si su tarjeta no la trae. Raspberry Pi: adaptador USB con enlace fijo `/dev/sim808` (`install.sh --sim808-usb VID:PID` instala la regla udev `99-sim808.rules`); Orange Pi PC: `/dev/ttyS1` o `/dev/ttyS2` con el overlay `uart1`/`uart2` (a mano).
- **Teclado Hikvision DS-K1802EK:** envía cada tecla como una ráfaga Wiegand de 4 bits (`*` = 0x0A, `#` = 0x0B). Si se teclea rápido llegan ráfagas juntas de 8, 12 o 16 bits, que el firmware separa.
- **UART de la placa:**
  - Pi 3B: `/dev/serial0`, con `dtoverlay=disable-bt`;
  - Orange Pi PC: UART3, `/dev/ttyS3` (overlay `uart3`).
- Las soldaduras SMD del micro ya fallaron una vez. `firmware/Prueba_Relevadores` sirve para revisar los relevadores.

## Protocolo UART v2.3

Formato: `AA CMD … CS 55`, donde `CS` es el XOR de los bytes de CMD hasta el último dato. Documento completo: `docs/protocolo/protocolo_uart_panel_control_acceso_v2.md`.

| CMD | Sentido | Trama |
|---|---|---|
| `0x10` tarjeta | ATmega → controlador | `AA 10 RR C1..C4 CS 55` |
| `0x11` RF | ATmega → controlador | `AA 11 C1..C4 CS 55` |
| `0x12` botón | ATmega → controlador | `AA 12 BB CS 55` |
| `0x13` PIN | ATmega → controlador | `AA 13 RR LL D1..D6 CS 55` (`#` envía, `*` borra, máximo 6 dígitos, 10 s de inactividad) |
| `0x20` relevador | controlador → ATmega | `AA 20 RR T1 T2 CS 55` |
| `0x14` entrada | ATmega → controlador | `AA 14 II SS CS 55` (`SS` 1 = presencia/LOW, 0 = libre; en cada cambio y cada 5 s) |
| `0x21` config. entrada | controlador → ATmega | `AA 21 II MM RR T1 T2 D1 D2 CS 55` (`MM` 0 botón, 1 sensor; `RR` salida 0–3; `T` pulso 100–65000 ms; `D` antirrebote 20–2000 ms) |
| `0x22` confirmación | ATmega → controlador | `AA 22 II MM RR T1 T2 D1 D2 CS 55` (eco de lo guardado en EEPROM) |
| `0x23` leer entrada | controlador → ATmega | `AA 23 II CS 55` |

En `0x10`, una lectura de 34 bits lleva los 32 bits de datos completos (`Wiegand34::getCode32()`); la de 26 bits, `(facility << 16) | tarjeta`. El daemon busca QR → tarjeta con el código completo → tarjeta con los 24 bits bajos (número impreso).

Un cambio al protocolo toca el firmware, el documento y el daemon (`panel/backend/acceso`) en el mismo cambio.

## Panel (`panel/`)

- **Backend (`panel/backend`, paquete `acceso`):**
  - Python ≥ 3.9, FastAPI, pyserial y SQLite en modo WAL;
  - tres servicios systemd: `acceso-daemon` (UART y autorización), `acceso-web` (API y web local en el puerto 8080) y `acceso-cloud` (agente de sincronización con la nube, paquete `acceso.cloud`);
  - el daemon es el único dueño del puerto serie y atiende un **socket Unix** (`/run/acceso/daemon.sock`, variable `DAEMON_SOCKET`, modo 0600; `RuntimeDirectory=acceso` en `acceso-daemon.service`): por ahí la web (`POST /api/outputs/{id}/test`, botón "Probar") y el agente piden probar una salida; orígenes de log 4 = "Remota", 5 = "Prueba", 6 = "Llamada" y 7 = "QR";
  - el daemon atiende además el SIM808 (hilo `gsm`, operación `gsm_status` del socket) si `GSM_PORT` tiene valor **y** el módulo está activado en `call_settings`;
  - configuración en `/etc/acceso/acceso.env`; credenciales de la nube en `/etc/acceso/cloud.env` (0600, `acceso:acceso`).
- **Esquema v10** (v9 + `input_settings`, solo local, sin sincronizar) · **Esquema v9** (v8 + `qr_codes`, `qr_uses` solo local, `qr_settings` y `permissions.qr_reader_mask`; los QR nacen sin lectores habilitados): `qr_codes` (anfitrión `holder_id`, código decimal que empieza con el dígito de QR, `valid_from`/`valid_until` en UTC, `max_uses` 1–100), `qr_uses` (usos por QR y lector; no se sincroniza), `qr_settings` (una fila: `digit` 1–9, 9 por omisión; `max_active` 1–100000, 1000 por omisión). Resto del esquema, de v8: (v7 + `phones`, `call_settings` y `permissions.allow_call`, apertura por llamada apagada por omisión; v7 añadió `permissions.allow_remote`): `holders` (persona o domicilio, PIN único de 4–6 dígitos), `cards`, `controls`, `control_buttons`, `permissions` (`output_mask`, `card_reader_mask`, `pin_reader_mask`, `allow_rf`, `allow_remote`, `allow_call`, días y horario), `holder_permissions`, `outputs` (con `alias`), `phones` (10 dígitos, número único), `call_settings` (una fila: `enabled`, `mode` `single`/`menu`, `output_id`, `menu_mask`, `default_output`, `call_limit_per_minute` 1–20) y `access_logs`. Las tablas replicadas llevan `uuid`, `updated_at` y `origin`; `sync_outbox` (con triggers y la guarda `sync_guard`) y `sync_state` sirven a la sincronización.
- **Migraciones:** `acceso/migrate.py`, con bloqueo de archivo, una transacción y respaldo atómico en modo 0600 (máximo 3 copias).
- **Frontend (`panel/frontend`):** Next.js con exportación estática que sirve el backend; pruebas con Vitest.
- **Pruebas:**
  - backend: `cd panel/backend && .venv/bin/pytest` (864 pruebas);
  - frontend: `cd panel/frontend && npm test` (123 pruebas), además de `npm run lint` y `npm run build`.
- **Paquete:** `panel/deploy/build_release.sh` genera `panel/dist/acceso-panel-AAAAMMDD.tar.gz`; se instala en la placa con `deploy/install.sh`. Último paquete: 20261021 (PIN, permisos v5 y abreviaturas).
- **Desarrollo en Mac:**
  - `panel/backend/.env` (ignorado por git), con `UART_PORT=/dev/cu.usbmodem…` y `DAEMON_SOCKET=data/daemon.sock` (el mismo valor para el daemon y la web; en la Mac no existe `/run/acceso`);
  - base de prueba en `panel/backend/data/`;
  - el simulador Tkinter y el daemon no pueden compartir el puerto serie.

## Convenciones

- Los códigos de tarjeta y RF se muestran **en decimal**.
- **El PIN nunca aparece en logs ni en el journal:** los logs de PIN llevan `code = NULL`. Las listas exponen `has_pin`, no el PIN.
- **Motivos de log:** 11 = "Titular desconocido" (apertura remota de un titular que no existe); 12 = "Teléfono desconocido"; 13 = "Límite de llamadas"; 14 = "QR desconocido"; 15 = "QR fuera de vigencia"; 16 = "QR ya usado en este lector"; 17 = "Método no permitido en este lector" (una tarjeta en un lector sin la casilla Tarjeta registra 17 (antes 3); un PIN sin permiso sigue registrando 9). 18 = "Sin presencia en el sensor" (el sensor condiciona la salida; no gasta usos de QR).
- **Logs:** el motivo 5 (control RF desconocido) **ya no se registra** (solo lo ve "Escuchar"). Panel y nube guardan los logs **30 días**: el panel y un trabajo `pg_cron` (`access-logs-retention`) borran los más viejos, y la nube descarta al entrar los del motivo 5, los anteriores a la última purga y los de más de 30 días (los paneles necesitan NTP).
- **Bloqueo de PIN:** 5 fallos en 5 minutos bloquean ese lector durante 5 minutos (motivo 10).
- **Tabla de permisos:** abrevia `S1–S4` (salidas) y `L1–L4` (lectores).
- **Errores de la API:** `{"detail": "<texto en español>"}`.
- **Nunca subir** bases SQLite, respaldos ni `.env`: tienen nombres reales y PIN en texto plano. El repositorio es **público**.

## Infraestructura y despliegue (desde 2026-12-21)

- **Producción:** `https://accesscore.cloud`.
  - **VPS de la web y EMQX:**
    - contenedor `accesscore-web` (imagen de GHCR) detrás del Traefik de Bluehost;
    - EMQX como stack de Portainer, con `APP_URL=https://accesscore.cloud`;
    - MQTTS en `mqtt.accesscore.cloud:8883`; paneles web en `emqx.accesscore.cloud` y `portainer.accesscore.cloud`;
    - el servidor de la VPN de soporte.
  - **VPS de la base de datos:** Supabase self-hosted en `https://supabase.accesscore.cloud`. La API y Studio comparten dominio; Studio pide usuario y contraseña.
    - Solo corren Postgres, Auth, PostgREST, Meta, Studio y el gateway.
    - Postgres no está expuesto a internet. Hay un respaldo diario con `pg_dump` en la misma VPS (falta copiarlo fuera).
- **Despliegue de la web:** un push a `main` que toque `cloud/**` ejecuta `.github/workflows/deploy-cloud-vps.yml`, que hace lint y tipos, construye la imagen, la sube a GHCR y despliega por SSH con la llave forzada del usuario `deploy` (`cloud/infra/vps/deploy.sh`). Si la versión nueva no queda sana, regresa a la anterior. Para forzarlo sin cambios: `gh workflow run deploy-cloud-vps.yml --ref main`.
  - Las variables `NEXT_PUBLIC_SUPABASE_*` del repositorio van dentro de la imagen.
  - Los secretos del servidor viven en el `.env` de la VPS y nunca en el repositorio.
- **Migraciones:** van **siempre a prod y a dev**.
  - **Prod:** por un túnel SSH al contenedor `supabase-db` y `npx supabase db push --db-url …`. La contraseña se lee del `.env` de la VPS sin mostrarla.
  - **Dev:** `npx supabase db push --linked`.
- **Dev:** Vercel + Supabase cloud (proyecto Access-Core-DEV), con una copia de los datos de antes de la migración. EMQX valida contra prod, así que los paneles vinculados en dev no tienen MQTT (falta decidir el ambiente de dev).
- **Paneles:** `CLOUD_URL=https://accesscore.cloud` y `MQTT_URL=mqtts://mqtt.accesscore.cloud:8883` en `/etc/acceso/cloud.env`.
- **VPN de soporte (WireGuard):**
  - **Red:** `10.66.0.0/24`. El servidor es `.1`, la Mac del dueño `.2` y los paneles van desde `.10` (`ac-grutas-iii-01` = `10.66.0.10`). Puerto UDP `51820`.
  - **Aislamiento:** solo la Mac entra a los paneles; los paneles no se ven entre sí ni entran a la VPS.
  - **IP en la nube:** el agente reporta la IP de `wg0` (`panels.vpn_ip`), que el admin ve en la pestaña Paneles.
  - **Alta de un panel:** la llave se genera en el panel, se agrega su `[Peer]` en el servidor y se recarga con `wg syncconf` (sin cortar a los demás).
  - **Actualización remota:** `scp` del paquete y `sudo systemd-run --unit=acceso-actualizacion --wait ./deploy/install.sh`.
- **Instalación estándar de paneles (Orange Pi PC + Armbian):** el procedimiento completo está en `docs/instalacion/` (HTML y PDF), **fuera de git**: contiene la contraseña estándar de Linux de los paneles. Resumen:
  - usuario `admin`, hostname `ac-<instalación>-<nn>`;
  - SSH solo con llave (sin root ni contraseña);
  - `noatime` y sin actualizaciones automáticas de apt;
  - paquetes en `~/panel_web/acceso-panel-AAAAMMDD/`;
  - SIM808 USB con PL2303 (`install.sh --sim808-usb 067b:2303`).
- **Nunca subir** a este repositorio público IPs de servidores, contraseñas, llaves ni el contenido de `docs/instalacion/`.

## Estado (2026-12-22)

- **Panel local:** terminado y en uso (PIN, permisos por método y abreviaturas). En `develop`, sin confirmar: esquema v7, agente `acceso-cloud`, página "Nube" y casilla "Permitir apertura remota".
- **Plataforma en la nube (`cloud/`):**
  - **etapa 1 implementada** en `develop` (sin confirmar), con revisión por tarea y revisión final: Next.js 16 + Supabase + EMQX. Diseño en `docs/superpowers/specs/2026-10-26-plataforma-nube-design.md`, plan en `docs/superpowers/plans/2026-10-26-plataforma-nube-etapa1.md` y decisiones de Claude en `docs/superpowers/plans/2026-10-26-plataforma-nube-etapa1-decisiones.md`;
  - cuentas creadas con correo y contraseña (autoconfirmadas), sin invitaciones;
  - **pruebas:** `cd cloud && npm test` (806), `npm run test:db` (645, pgTAP contra el Supabase local) y el E2E local `bash cloud/e2e/run_e2e.sh`; despliegue en `cloud/docs/despliegue.md`;
  - **despliegue:** ver "Infraestructura y despliegue". Las migraciones están aplicadas en prod (self-hosted) y en dev hasta `panel_vpn_ip`.
  - **Controles por panel, actualizar logs y prueba de salidas** (diseño `docs/superpowers/specs/2026-10-30-controles-por-panel-logs-y-prueba-de-salidas-design.md`, plan en `docs/superpowers/plans/2026-10-30-controles-por-panel-logs-y-prueba-de-salidas.md`), implementado en `develop` sin confirmar:
    - **controles por panel:** cada botón se vincula por panel (`control_button_panels`, con `output_index` por panel; `control_buttons` ya no lo tiene) y cada panel recibe solo sus botones. La migración vincula cada botón vivo a los paneles reclamados, importando, en revisión o activos de su instalación (no a los revocados ni a los pendientes). El esquema local pasó a v7 con la etapa 3;
    - **"Actualizar logs"** en la página de logs de la nube: publica `upload_logs` en `acc/<code>/cmd` y el agente sube los logs pendientes al momento (`panels.logs_uploaded_at`, `installations.logs_requested_at`);
    - **"Probar" salida** en la web local y en la nube (admin y técnico): la nube guarda la orden en `panel_commands`, publica `test_output` (vigencia 10 s) y el agente informa el resultado por `POST /api/device/v1/command-result`. **EMQX no cambia.** El panel necesita la hora correcta (NTP), porque compara `expires_at` con su reloj; `install.sh` ya habilita NTP.
  - **API pública, etapa 2A** (plan `docs/superpowers/plans/2026-11-02-api-publica-etapa2a.md`), implementada en `develop` sin confirmar:
    - API REST `/api/v1` (titulares, tarjetas, PIN, controles por panel, perfiles y reglas, y lectura de paneles, salidas, logs y estado de sincronización), con documento OpenAPI en `GET /api/v1/openapi.json` y guía en `cloud/docs/api.md`;
    - llaves `acc_…` que crea el admin en la pestaña **API** del tenant (se muestran una sola vez, máximo 10 vivas); actúan como admin del tenant; límite de peticiones por minuto por llave (1–5000, 120 por omisión; lo fija el admin al crearla o lo edita en la pestaña **API**); `Idempotency-Key` opcional (no en las rutas de PIN); migración `20261102181107_api_keys.sql` (tablas `api_*` y trabajo `api-tables-cleanup`), sin variables de entorno nuevas;
  - **Apertura remota, etapa 3** (plan `docs/superpowers/plans/2026-11-02-apertura-remota-etapa3.md`), implementada en `develop` sin confirmar:
    - panel: esquema v7, casilla "Permitir apertura remota", operación `remote_open` del daemon (origen 4 "Remota", motivo 11 "Titular desconocido") y orden MQTT `remote_open` en el agente;
    - nube: migración `20261102225408_remote_open.sql` (`profile_panel_rules.allow_remote`; `panel_commands` con `kind='remote_open'`, `holder_id` y `reason`), casilla en el editor de reglas y `POST /api/v1/installations/{installationId}/outputs/{outputId}/open`;
    - **orden de despliegue:** primero la nube (`db push --remote` y enseguida Vercel), después el paquete del panel; un panel v6 con la nube nueva funciona pero reemplaza sus permisos en cada reconciliación diaria; un panel v7 con la nube vieja no puede subir cambios ni vincularse (la nube vieja rechaza `allow_remote`) y su reconciliación devuelve `allow_remote` a 0, así que para revertir la nube primero se regresan los paneles a v6; volver a v6 exige restaurar `access_control_backup_v6.sqlite`;
  - **Escuchar, Borrar logs y retención de 30 días** (diseño `docs/superpowers/specs/2026-11-09-logs-escucha-y-retencion-design.md`), implementado en `develop` sin confirmar:
    - **Escuchar** un control RF (web local `POST /api/controls/listen` y nube, orden `listen_rf` con resultado `rf_code`; operación `listen_rf` del socket del daemon, 10 s);
    - **Borrar logs** en la nube (solo admin; `installations.logs_cleared_at`, `log_purges`, RPC `purge_installation_logs`, aviso MQTT `{type:"sync"}`): los paneles borran sus logs hasta esa marca al sincronizar;
    - migración `20261109195504_logs_listen_retention.sql` (sin variables nuevas). Orden de despliegue: primero la nube, después el paquete del panel; un panel anterior no escucha ni borra por orden de la nube;
  - **Eliminar instalación** (solo admin, zona de peligro en la pestaña Paneles; implementado en `develop` sin confirmar): `public.delete_installation` borra físicamente todos sus datos en la nube y sus paneles; el panel recibe 401, conserva su base local y vuelve a registrarse como pendiente. La API pública no elimina instalaciones.
  - **Cambiar contraseña sin correo** (diseño `docs/superpowers/specs/2026-12-21-cambiar-contrasena-usuario-design.md`, plan `docs/superpowers/plans/2026-12-21-cambiar-contrasena-usuario.md`), en `develop` sin confirmar: el admin del tenant (solo miembros exclusivos del tenant) y el súper admin (cualquier usuario, desde Tenants → Usuarios) ponen la contraseña y se cierran las sesiones; migración `20261221053325_auth_revoke_user_sessions.sql`; primero la base y después la web;
  - **Lotes de la API** (diseño `docs/superpowers/specs/2026-11-24-api-lotes-design.md`, solicitud de WEADMI), implementado en `develop` sin confirmar: `POST /api/v1/installations/{id}/{holders,cards,controls}/batch` (hasta 200 elementos, resultado por elemento con el mismo status/code/message que el endpoint individual, `idempotency_key` por elemento en el mismo espacio que `Idempotency-Key`, una revisión y un aviso por lote, un lote = una petición para el límite) y búsqueda `GET .../cards?codes=` y `.../controls?rf_codes=`. Migración `20261124050849_api_batch.sql` (modo lote en `bump_revision` con el encabezado `x-acc-batch`, `api_batch_begin`/`api_batch_end`, trabajo `api-batches-expire`); el pull ya no parte un grupo de filas con la misma revisión. La huella de idempotencia usa JSON canónico (acepta la anterior). Sin variables nuevas; primero la base y después la web;
  - **Apertura por llamada (SIM808)** (diseño `docs/superpowers/specs/2026-11-24-apertura-por-llamada-design.md`, plan `docs/superpowers/plans/2026-11-24-apertura-por-llamada.md`), implementado en `develop` sin confirmar:
    - panel: esquema v8, hilo `gsm` del daemon (`ATE0`, `AT+CLIP=1`, `AT+DDET=1`, `AT+CMEE=2`, y `AT+CCWA=0` opcional: si responde ERROR solo avisa en el journal), menú "Llamadas" (activar, modo "Una salida" que cuelga con `ATH` y abre sin contestar, o "Varias salidas" que contesta con `ATA` y espera la tecla 1–4 durante 8 s, salida predeterminada opcional, "Aperturas por minuto por número" 1–20, 3 por omisión, y estado del módulo), página "Teléfonos" (solo con el módulo activado; alta con el módulo apagado → 422 "Activa el módulo de llamadas para agregar teléfonos.") y casilla "Permitir llamada" (`allow_call`). Al desactivar el módulo (con confirmación) se borran los teléfonos locales. Logs: origen 6 "Llamada", motivos 12 "Teléfono desconocido" y 13 "Límite de llamadas", número completo en `credential_label`;
    - nube: migración `20261125025657_phones_calls.sql` (`phones`, `panel_call_settings`, `profile_panel_rules.allow_call`), pestañas Teléfonos y Llamadas (solo admin edita), API `/api/v1/.../phones`. El agente v8 manda `X-Acc-Schema: 8`; sin él la nube no envía `phones`, `call_settings` ni `allow_call` (y el snapshot de esas tablas responde 400). `phones` solo viaja a paneles v8 con el módulo activado;
    - **orden de despliegue:** primero la nube (`db push --remote` con `phones_calls` y enseguida Vercel), después el paquete del panel v8. Un panel v7 con la nube nueva ignora teléfonos y llamada. Un panel v8 con la nube vieja no puede subir cambios ni vincularse (la nube vieja rechaza `allow_call`, `phones` y `call_settings`), y su reconciliación devuelve `allow_call` a 0. Por eso primero se actualiza la nube y después los paneles. No se revierte la nube con paneles v8. Volver a v7 exige restaurar `access_control_backup_v7.sqlite`;
    - **riesgos:** el identificador de llamada (CLIP) se puede falsificar: es un método de menor confianza que la tarjeta o el PIN (por eso está apagado por omisión, con límite por minuto y todo en el log). El modo "Varias salidas" **contesta**, así que al que llama se le puede cobrar; "Una salida" no contesta. Probar `AT+DDET` (DTMF) con el módulo y el operador reales antes de prometer el menú;
  - **Códigos QR** (diseño `docs/superpowers/specs/2026-11-26-codigos-qr-design.md`), implementado en `develop` sin confirmar:
    - lector **ZK-QR-500** en un lector Wiegand: manda el número decimal del QR por Wiegand 34 como si fuera una tarjeta (`0x10`); **el protocolo UART no cambia**. Cada QR es de un titular (anfitrión) y respeta sus permisos; casilla **QR** por lector en la tabla de permisos (`qr_reader_mask`, junto a Tarjeta y PIN); "N usos" = N lecturas válidas **por lector**, contadas en cada panel sin red; sin edición (se revoca y se crea otro); la misma lectura en 3 s se ignora;
    - panel: esquema v9, página "QR" de la web local y agente con `X-Acc-Schema: 9`. Origen de log 7 "QR", motivos 14–17;
    - nube: migración `20261126224031_qr_codes.sql` (`qr_codes`, `installations.qr_digit`/`qr_max_active`, `profile_panel_rules.qr_reader_mask`, trabajo `qr-codes-expire` a las 8:50 UTC, errores con SQLSTATE `PT422` que PostgREST traduce a 422), página QR y ajustes (solo admin), API `/api/v1/installations/{id}/qr-codes` (devuelve solo el número; la app genera la imagen). Sin variables nuevas. Una tarjeta no puede usar un código del rango de QR;
    - **orden de despliegue:** primero la nube (`db push --remote` con `qr_codes` y enseguida Vercel), después el paquete del panel v9. Un panel v8 con la nube nueva ignora los QR. No se revierte la nube con paneles v9. Volver a v8 exige restaurar `access_control_backup_v8.sqlite`;
    - **riesgos:** el QR se puede fotografiar y compartir (abre para quien lo presente dentro de su vigencia y usos; usar vigencias cortas); la vigencia depende del reloj del panel (NTP);
  - **Quitar panel revocado** (diseño `docs/superpowers/specs/2026-12-15-quitar-panel-revocado-design.md`, plan `docs/superpowers/plans/2026-12-15-quitar-panel-revocado.md`), implementado en `develop` sin confirmar: botón "Quitar" (solo admin) en los paneles revocados de la pestaña Paneles; `panels.removed_at`, RPC `remove_revoked_panel` y migración `20261215230345_remove_revoked_panel.sql`; los logs se conservan hasta la purga diaria. Primero `db push`, después la web;
  - **IP de la VPN del panel** (diseño `docs/superpowers/specs/2026-12-21-ip-vpn-panel-design.md`, plan `docs/superpowers/plans/2026-12-21-ip-vpn-panel.md`), en `develop` sin confirmar: el agente manda `X-Acc-Vpn-Ip` (IPv4 de `wg0`, o `-` sin VPN), la nube la guarda en `panels.vpn_ip` (migración `20261221074015_panel_vpn_ip.sql`) y solo el admin la ve en Paneles; cualquier orden de despliegue;
  - **Entradas IN1/IN2: botón o sensor** (diseño `docs/superpowers/specs/2026-12-21-entradas-boton-sensor-design.md`, plan `docs/superpowers/plans/2026-12-21-entradas-boton-sensor.md`), en `develop` sin confirmar: protocolo v2.3, esquema v10 y motivo 18 (también en la apertura remota de la nube); **reprogramar el ATmega y después instalar el paquete v10**;
  - **Siguiente paso:** etapa 2B (webhooks).
- **Desarrollo de la nube en la Mac:** Supabase local (`cd cloud && npx supabase start`), `cloud/.env.local` (ignorado). Si la web del panel ocupa el puerto 3000, la nube arranca en el 3001. El agente del panel se prueba con `CLOUD_URL=http://localhost:3001 MQTT_URL= CLOUD_CREDENTIALS_PATH=data/cloud.env .venv/bin/python -m acceso.cloud` desde `panel/backend`.
- **Python en la placa:** `constraints.txt` fija `anyio` 4.15.1, que pide Python ≥ 3.10; confirmar la versión de la placa antes de instalar.
- **Paneles instalados (2026-12-22):** Raspberry Pi (Lago Amadeo) y Orange Pi `ac-grutas-iii-01` (Grutas III, VPN `10.66.0.10`), los dos con el paquete `acceso-panel-20261222` (esquema v10) y el firmware de entradas (v2.3).
- **Pendientes del dueño en hardware:**
  - probar el teclado real;
  - probar las entradas en modo sensor con una fotocelda o un lazo real (ver `panel/README.md`);
  - reconectar el adaptador PL2303 del SIM808 de la Raspberry (no aparece `/dev/sim808`) y probar CLIP, `ATH`, `ATA` y DTMF;
  - probar el ZK-QR-500 con la placa (ver `panel/README.md`, "Códigos QR"), con el reloj sincronizado (NTP);
  - fijar la IP de la Orange Pi en el sitio de grutas-III (de preferencia, una reserva en el router).
- **Opcional ofrecido:** que `build_release.sh` no meta metadatos de macOS en el `.tar.gz`, que causan avisos inofensivos de `tar` en la placa.
