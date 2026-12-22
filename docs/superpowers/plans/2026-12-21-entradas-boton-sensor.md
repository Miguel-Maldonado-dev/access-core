# Entradas IN1/IN2: botón con pulso configurable o sensor de presencia — plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Objetivo:** cada entrada del ATmega puede ser botón de salida, con pulso y antirrebote configurables, o sensor de presencia que condiciona una salida. La configuración se guarda en la EEPROM y el motivo 18 llega hasta la apertura remota de la nube.

**Arquitectura:** el protocolo UART pasa a v2.3 con `0x14`, `0x21`, `0x22` y `0x23`. El firmware guarda la configuración en EEPROM e informa el estado del sensor. El daemon (esquema v10, tabla `input_settings`) manda la configuración, sigue el estado de cada entrada con caducidad y condiciona las aperturas. La web local tiene la página "Entradas". La nube agrega el motivo 18.

**Stack:** C++ Arduino (ATmega328P), Python 3.9+ (pytest), Next.js con exportación estática (Vitest) para la web local, y Next.js 16 para la nube.

**Spec:** `docs/superpowers/specs/2026-12-21-entradas-boton-sensor-design.md`

## Restricciones globales

- Textos de la interfaz y errores en español. Errores de la API del panel: `{"detail": "<texto>"}`.
- **Git:** sin commits ni `git add`/`stash`. Donde el formato pide "Commit", se omite.
- **Trama:** `AA CMD … CS 55`, con CS = XOR desde CMD hasta el último dato. Los enteros de 16 bits van MSB primero.
- **Tramas exactas:**
  - `0x14`: `AA 14 II SS CS 55`. `SS` vale 1 con presencia (LOW) y 0 si está libre.
  - `0x21`: `AA 21 II MM RR T1 T2 D1 D2 CS 55`.
  - `0x22`: `AA 22 II MM RR T1 T2 D1 D2 CS 55`.
  - `0x23`: `AA 23 II CS 55`.
  - `II` es 0 o 1. `MM` vale 0 (botón) o 1 (sensor). `RR` es una salida de 0 a 3. `T` es la duración (100–65000 ms) y `D` el antirrebote (20–2000 ms).
- **Valores por omisión:** modo botón, 3000 ms y antirrebote de 50 ms. En modo sensor se propone un antirrebote de 200 ms.
- **Tiempos:** `0x14` en cada cambio y cada **5 s**. El estado caduca a los **15 s** (Desconocido = sin presencia). La confirmación del `0x22` se espera **2 s**, con **3** intentos, y luego se reintenta cada **60 s** mientras la entrada no esté confirmada.
- **Motivo 18:** "Sin presencia en el sensor" (`REASON_NO_PRESENCE = 18`). En `remote_open` bloqueado se responde `detail` = "Sin presencia en el sensor".
- **Qué condiciona el sensor:** tarjeta, PIN, QR, RF, `remote_open` y llamada. **"Probar" no.** El botón (modo botón) siempre abre su salida fija en el ATmega.
- **El sensor se revisa antes de consumir el uso de un QR.** Un 18 no gasta usos.
- **Esquema local v10.** `input_settings` no se sincroniza (sin `uuid` ni triggers). El agente manda `X-Acc-Schema: 10`.
- **Pruebas:**
  - panel: `cd panel/backend && .venv/bin/pytest`;
  - web local: `cd panel/frontend && npm test && npm run lint && npm run build`;
  - nube: `cd cloud && npm test && npm run lint && npx next typegen && npx tsc --noEmit`.

## Puntos de revisión

1. **Estado obsoleto:** con un `0x14` de presencia de hace más de 15 s, el acceso se rechaza con 18. Lo prueba la tarea 3.
2. **Tramas mal formadas o fuera de rango** (`II = 2`, `MM = 5`, CS incorrecto): el parser del daemon las marca inválidas y el firmware las descarta. Lo prueban las tareas 1 y 2 (procedimiento manual).
3. **QR rechazado por 18:** no consume usos. Lo prueba la tarea 3.
4. **Firmware anterior** (nunca responde `0x22`): la entrada queda no confirmada, se reintenta cada 60 s y la salida condicionada se bloquea. Lo prueba la tarea 4.
5. **Apertura remota bloqueada:** la API de la nube responde `denied`, `reason` 18 y el `detail`. Lo prueba la tarea 6.

---

### Tarea 1: protocolo en el daemon

**Archivos:**
- Modificar: `panel/backend/acceso/protocol.py`.
- Pruebas: el archivo de pruebas del protocolo que ya existe en `panel/backend/tests/`.

**Interfaces que produce:**
- `@dataclass InputState(input_id: int, presence: bool)`, para `0x14`;
- `@dataclass InputConfig(input_id: int, mode: int, output_id: int, pulse_ms: int, debounce_ms: int)`, para `0x22`;
- las dos se agregan al tipo `Event` que devuelve `FrameParser.feed`;
- `build_input_config_command(cfg: InputConfig) -> bytes` (`0x21`);
- `build_input_config_query(input_id: int) -> bytes` (`0x23`);
- constantes `MODE_BUTTON = 0` y `MODE_SENSOR = 1`.

- [ ] **Paso 1: escribe las pruebas.** Deben cubrir:
  - `AA 14 01 01 14 55` se lee como `InputState(1, True)`;
  - `AA 22 00 01 02 0B B8 00 C8 <cs> 55` se lee como `InputConfig(0, 1, 2, 3000, 200)` (calcula el CS en la prueba);
  - con `II = 2`, `MM = 2`, `RR = 4`, una duración o antirrebote fuera de rango o un CS incorrecto, el resultado es `InvalidFrame`;
  - `build_input_config_command(InputConfig(1,0,1,5000,50))` es igual a `bytes([0xAA,0x21,1,0,1,0x13,0x88,0x00,0x32,cs,0x55])`;
  - `build_input_config_query(0)` es igual a `bytes([0xAA,0x23,0,0x23,0x55])`;
  - `build_input_config_command` lanza `ValueError` con valores fuera de rango.
- [ ] **Paso 2:** córrelas. Deben fallar.
- [ ] **Paso 3: implementa.** Sigue el estilo de `_decode` y `build_relay_command`, y respeta las longitudes de trama que espera `FrameParser`.
- [ ] **Paso 4:** pytest en verde.

### Tarea 2: firmware y documento del protocolo

**Archivos:**
- Modificar: `firmware/Firmware-Control-Acceso/Firmware-Control-Acceso.ino` y `docs/protocolo/protocolo_uart_panel_control_acceso_v2.md`.

**Interfaces:** las tramas de las restricciones globales. Debe ser compatible con lo que la tarea 1 parsea y construye.

- [ ] **Paso 1: escribe en el firmware la configuración por entrada.**
  - Una `struct` con `mode`, `outputId`, `pulseMs` y `debounceMs`, guardada con `EEPROM.get`/`EEPROM.put` junto con una firma (por ejemplo `0xAC01`).
  - Si la firma no es válida, carga los valores por omisión.
  - Solo escribe en la EEPROM si el valor cambia (`EEPROM.put` ya compara byte por byte; documéntalo).
- [ ] **Paso 2: implementa los dos modos.**
  - **Modo botón:** el `processExitButtons` actual, usando el `debounceMs` y el `pulseMs` de esa entrada.
  - **Modo sensor:** no activa el relevador ni envía `0x12`; envía `0x14` en cada cambio estable, después del `debounceMs`, cada 5000 ms, al arrancar y después de cada `0x21`.
- [ ] **Paso 3: lee `0x21` y `0x23`** en `processSerial`, junto a `0x20`.
  - Valida los rangos; si algo no cuadra, descarta la trama sin responder.
  - Un `0x21` válido se guarda en EEPROM y se responde con `0x22`; también se envía su `0x14` si la entrada quedó en modo sensor.
  - Un `0x23` responde con `0x22`.
  - Revisa que el búfer de recepción alcance para las tramas de 11 bytes.
- [ ] **Paso 4: compila.** Si existe `arduino-cli`:
  - `arduino-cli compile --fqbn arduino:avr:uno firmware/Firmware-Control-Acceso`;
  - reporta el uso de flash y RAM, que debe quedar por debajo del 90 %;
  - si falta la librería rc-switch 2.6.4, instálala con `arduino-cli lib install "rc-switch@2.6.4"`.

  Si no existe `arduino-cli`, **no lo instales**: reporta que el dueño debe compilar con el Arduino IDE.
- [ ] **Paso 5: actualiza el documento del protocolo a v2.3.**
  - Mapa de comandos y una sección por trama nueva, con un ejemplo y su checksum.
  - En la sección del botón, explica que la duración y el antirrebote son configurables, con 3000 ms y 50 ms por omisión.
  - Comportamiento de la EEPROM e historial de cambios.
  - Las secciones de responsabilidades y funciones del firmware.
- [ ] **Paso 6:** agrega a `panel/README.md` el procedimiento de **prueba manual** del firmware: duración configurada, modo sensor sin `0x12`, `0x14` en cada cambio y cada 5 s, y que la configuración sobrevive a un reinicio.

### Tarea 3: base local, estado de entradas y condición en los accesos

**Archivos:**
- Modificar: `panel/backend/acceso/constants.py` (`SCHEMA_VERSION = 10`, `REASON_NO_PRESENCE = 18`), `migrate.py` (agrega `_convert_v9`), el esquema base (`schema.py` o el SQL que use `migrate.py`), `access.py`, `output_test.py` (`remote_open`) y `calls.py`.
- Crear: `panel/backend/acceso/inputs.py`.
- Pruebas: archivos nuevos `tests/test_inputs.py` y `tests/test_migrate_v10.py`, y casos nuevos en las pruebas de acceso existentes.

**Interfaces que produce** (en `inputs.py`):
- la tabla `input_settings(input_id INTEGER PRIMARY KEY CHECK(input_id IN (0,1)), mode TEXT NOT NULL CHECK(mode IN ('button','sensor')), pulse_ms INTEGER NOT NULL CHECK(pulse_ms BETWEEN 100 AND 65000), output_id INTEGER CHECK(output_id BETWEEN 0 AND 3), debounce_ms INTEGER NOT NULL CHECK(debounce_ms BETWEEN 20 AND 2000))`, con las filas 0 y 1 en `button`, 3000 ms, nulo y 50 ms;
- `load_input_settings(conn) -> List[InputSetting]`;
- `save_input_setting(conn, setting) -> None`;
- `class InputMonitor`, segura entre hilos, con estos métodos:
  - `update(state: InputState, now: float)`;
  - `mark_confirmed(input_id, confirmed: bool)`;
  - `presence_for_output(conn, output_id, now) -> Optional[bool]`: devuelve `None` si ninguna entrada en modo sensor condiciona esa salida, `True` si alguna tiene presencia reciente (≤ 15 s) **y** está confirmada, y `False` en otro caso;
  - `snapshot(now) -> List[dict]`, con el estado de cada entrada (`presence` / `free` / `unknown`) y su confirmación.

- [ ] **Paso 1: escribe las pruebas.** Deben cubrir:
  - la migración de v9 a v10 crea la tabla con las dos filas por omisión y deja `user_version` en 10;
  - `presence_for_output`:
    - sin sensores → `None`;
    - con presencia de hace 3 s y confirmada → `True`;
    - con presencia de hace 16 s → `False`;
    - sin `update` → `False`;
    - con presencia pero no confirmada → `False`;
    - dos sensores en la misma salida, uno con presencia → `True`;
  - `handle_event` con una tarjeta válida hacia una salida con sensor sin presencia → `AccessOutcome(False, 18, None, log_id)`, sin `send`, y con un log `allowed = 0` y motivo 18;
  - con presencia → abre como hoy;
  - un QR válido rechazado por 18 deja `qr_uses` vacío;
  - el mismo comportamiento con PIN y con RF;
  - `remote_open` hacia una salida con sensor sin presencia → la respuesta lleva `reason` 18 y `detail` "Sin presencia en el sensor", sin `0x20`;
  - `test_output` sí envía `0x20` aunque el sensor no tenga presencia;
  - la llamada, en modo "Una salida" y en "Varias salidas" con la salida elegida sin presencia → log de llamada con motivo 18 y sin abrir.
- [ ] **Paso 2:** córrelas. Deben fallar.
- [ ] **Paso 3: implementa.**
  - `handle_event`, `OutputTester` y `CallAuthorizer` reciben un `InputMonitor` opcional, con `None` por omisión para no romper a quien ya los usa, y un `clock`.
  - La condición va **después** de la decisión permitida y **antes** de `send` y de registrar el uso del QR.
  - Si se cambia el código ya existente de ese lugar, se conserva igual lo demás.
- [ ] **Paso 4:** pytest completo en verde.

### Tarea 4: daemon (sincronización de configuración) y operaciones del socket

**Archivos:**
- Modificar: `panel/backend/acceso/daemon.py` y `daemon_socket.py` (o donde se registran las operaciones), y `inputs.py` (agrega `InputConfigSync`).
- Pruebas: un archivo nuevo, `tests/test_inputs_sync.py`.

**Interfaces:**
- Usa la tarea 1 (tramas y eventos) y la tarea 3 (`InputMonitor` y la tabla).
- Produce:
  - `class InputConfigSync(send, monitor, clock)`, con estos métodos:
    - `push_all(conn)`: envía el `0x21` de cada entrada;
    - `on_config(cfg: InputConfig)`: compara con la base y marca la entrada como confirmada o no;
    - `tick(conn, now)`: aplica el reintento a los 2 s (hasta 3 intentos) y luego cada 60 s mientras no esté confirmada;
  - las operaciones del socket:
    - `{"op":"inputs_status"}` → `{"ok": true, "inputs": snapshot}`;
    - `{"op":"inputs_reload"}` → recarga desde la base y hace `push_all`; responde `{"ok": true}`.

- [ ] **Paso 1: escribe las pruebas** con `send` falso y reloj falso. Deben cubrir:
  - `push_all` envía 2 tramas `0x21` correctas;
  - un `0x22` que coincide → confirmada;
  - uno que no coincide → no confirmada;
  - sin respuesta: reintentos a los 2, 4 y 6 s, y luego a los 60 s;
  - `inputs_reload` vuelve a enviar;
  - `inputs_status` devuelve el snapshot.
- [ ] **Paso 2:** córrelas. Deben fallar.
- [ ] **Paso 3: implementa.** En `_serve`, los eventos `InputState` van a `monitor.update` y los `InputConfig` a `sync.on_config`. `tick` se llama en el ciclo del daemon. Al arrancar o reabrir el puerto serie se llama a `push_all`.
- [ ] **Paso 4:** pytest completo en verde.

### Tarea 5: web local (API y página "Entradas")

**Archivos:**
- Crear: `panel/backend/acceso/web/routes/inputs.py` (`GET /api/inputs` y `PUT /api/inputs/{input_id}`, solo admin), la página `panel/frontend/src/app/(panel)/entradas/page.tsx` y sus componentes, y sus pruebas.
- Modificar: el registro de rutas en `web/app.py`, el menú del layout del panel (Entradas junto a Salidas) y la etiqueta del motivo 18 en el frontend (donde se traducen los motivos).

**Interfaces:**
- Usa `load_input_settings`, `save_input_setting` y las operaciones del socket `inputs_status` e `inputs_reload` de la tarea 4.
- Produce:
  - `GET /api/inputs` → lista de `{input_id, mode, pulse_ms, output_id, debounce_ms, state, confirmed}`. Con el daemon caído, `state = "unknown"` y `confirmed = false`.
  - `PUT /api/inputs/{id}` con `{mode, pulse_ms, output_id, debounce_ms}`. Valida:
    - en `sensor`, `output_id` es obligatorio (0–3);
    - en `button`, `output_id` se guarda nulo.

    Errores 422 en español. Después de guardar, llama a `inputs_reload`.

- [ ] **Paso 1: escribe las pruebas.** Deben cubrir:
  - API con pytest: lectura, guardado válido, cada validación (422 con texto en español), técnico o sin sesión → 401 o 403, y que el guardado pide `inputs_reload`;
  - página con Vitest:
    - cambiar a sensor muestra el selector de salida (con el alias o S1–S4) y propone 200 ms de antirrebote si estaba en 50;
    - el aviso "El ATmega no confirmó la configuración. Revisa que tenga el firmware nuevo." cuando `confirmed` es falso;
    - estados Presencia, Libre y Desconocido;
    - el motivo 18 en la página de logs.
- [ ] **Paso 2:** córrelas. Deben fallar.
- [ ] **Paso 3: implementa** con el estilo de la página Salidas. La página refresca el estado cada 3 s mientras está abierta.
- [ ] **Paso 4:** pytest, `npm test`, `npm run lint` y `npm run build` en verde.

### Tarea 6: nube

**Archivos:**
- Modificar: `cloud/src/lib/log-view.ts` (motivo 18), `cloud/src/lib/panel-commands.ts` (agrega 18 a `MOTIVOS_DENEGADA`), la UI que muestra el resultado de la apertura remota (que muestre el `detail` cuando es `denied`), `cloud/src/lib/api/openapi.ts` y `cloud/docs/api.md` (el motivo 18 en la respuesta de `/open`).
- Pruebas: `cloud/tests/ui/log-view.test.ts` y las pruebas de apertura remota existentes (`tests/api/remote-open.test.ts`).

- [ ] **Paso 1: escribe las pruebas.** Deben cubrir:
  - `reasonLabel(18)` es "Sin presencia en el sensor";
  - una orden `remote_open` terminada con `status` failed y `reason` 18 hace que `/open` responda `{status:"denied", reason:18, detail:"Sin presencia en el sensor"}`.
- [ ] **Paso 2:** córrelas. Deben fallar.
- [ ] **Paso 3: implementa.**
- [ ] **Paso 4:** `npm test`, lint y tsc en verde.
- [ ] **Paso 5: documenta.**
  - En `CLAUDE.md`:
    - la tabla del protocolo (v2.3, con las tramas nuevas);
    - Hardware (D11 y D12 configurables);
    - el esquema v10 y el motivo 18 en las convenciones;
    - una línea en Estado con el diseño, el plan y "reprogramar el ATmega y después instalar el paquete v10".
  - En `panel/README.md`: la sección "Entradas" y la reversión a v9 (restaurar `access_control_backup_v9.sqlite`).
