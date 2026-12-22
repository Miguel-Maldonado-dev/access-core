# Entradas IN1/IN2: botón con pulso configurable o sensor de presencia — diseño

Fecha: 2026-12-21. Alcance:
- firmware del ATmega (`firmware/Firmware-Control-Acceso`);
- protocolo UART (`docs/protocolo/`);
- daemon y web local del panel (`panel/`);
- en la nube, solo la etiqueta del motivo nuevo y el resultado de la apertura remota.

## Por qué

Las entradas D11 (IN1) y D12 (IN2) del ATmega son botones de salida: abren directamente el relevador 1 o 2 durante 3000 ms fijos. El dueño quiere:
- poder cambiar esa duración desde la web local;
- poder usar las entradas como **sensores de presencia** (fotocelda o lazo magnético que mandan LOW al detectar), para que una salida solo abra si hay un vehículo o una persona frente a ella.

## Decisiones del dueño

- Cada entrada tiene dos modos:
  1. **Botón de salida**, como hoy, con la duración del pulso configurable desde la web local.
  2. **Sensor de presencia:** la entrada se asigna a una salida, y esa salida solo se abre con un medio de acceso válido si el sensor detecta presencia (entrada en LOW). Si no detecta, no se abre.
- **La configuración se guarda en la EEPROM del ATmega.**
- Si una **apertura remota** se rechaza por falta de presencia, se **devuelve un mensaje** que lo indica.

## Decisiones de Claude (aprobadas en el chat)

- **La SBC decide**, como con el resto de los accesos. El ATmega informa el estado del sensor y la SBC rechaza con un motivo de log nuevo: **18 "Sin presencia en el sensor"**.
- **Qué medios condiciona:** todos los que pasan por la SBC para esa salida, es decir tarjeta, PIN, QR, control RF, apertura remota y llamada.
- **"Probar"** (web local y nube) **no** se condiciona: sirve para revisar el relevador.
- **Dos sensores en la misma salida:** basta con que **cualquiera** detecte presencia.
- **Solo en el panel local:** la configuración no se sincroniza con la nube por ahora.

## Decisiones de Claude tras la revisión del diseño

- **Varias salidas en un mismo acceso:** se abren las salidas permitidas cuyo sensor detecta presencia, o que no tienen sensor. Solo si **todas** quedan bloqueadas por el sensor, el acceso se registra como rechazado con motivo 18. Si al menos una abre, es un único log permitido, como hoy. **[decisión de Claude]**
- **La presencia se revisa antes de los contadores de cada medio:** un rechazo por 18 **no consume** usos de un QR (`qr_uses`) ni cuenta como fallo de PIN (motivo 10). En la llamada, cuenta para el límite por minuto igual que cualquier llamada atendida. En el modo "Varias salidas" se contesta (`ATA`) como hoy, se espera la tecla y, si la salida elegida no tiene presencia, se cuelga y se registra el 18. **[decisión de Claude]**
- **Estado obsoleto (falla cerrada):** en modo sensor, el ATmega reenvía `0x14` de cada entrada **cada 5 s** además de en cada cambio. Si el daemon no recibe un `0x14` de una entrada en **15 s**, la pasa a **Desconocido**, es decir, sin presencia. Así, un ATmega caído o un cable suelto no dejan la salida abierta por un "presencia" viejo. **[decisión de Claude]**
- **El botón ignora los sensores:** una entrada en modo botón abre su salida fija (IN1 → S1, IN2 → S2) directamente en el ATmega, aunque la otra entrada sea un sensor asignado a esa misma salida. El botón es la salida de emergencia o peatonal y no depende de la SBC. Cada entrada en modo botón tiene **su propia duración**. **[decisión de Claude]**
- **Fuente de verdad: SQLite.** El daemon manda su configuración al ATmega al arrancar y cuando cambia; la EEPROM es la copia que usa el ATmega cuando la SBC no está. Mientras una entrada esté **no confirmada**, el daemon reintenta el envío **cada 60 s**, y la página muestra el aviso hasta que llegue un `0x22` que coincida. **[decisión de Claude]**
- **Validación en la web local:**
  - en modo sensor, la salida debe existir (0–3);
  - se permite que las dos entradas apunten a la misma salida (basta una con presencia);
  - cambiar de modo no afecta un pulso que ya está en curso.

  **[decisión de Claude]**
- **Memoria del ATmega:** se comprueba al compilar (flash y RAM) que caben los comandos nuevos y la EEPROM. Si no cabe, se avisa antes de seguir.

## Comportamiento

### Modo botón (como hoy)

- IN1 abre S1 e IN2 abre S2, directamente en el ATmega y sin esperar a la SBC.
- Antirrebote **configurable por entrada** (`debounce_ms`, de 20 a 2000 ms; 50 ms por omisión en modo botón, como hoy); mantener presionado no repite.
- Envía `0x12` para el log, igual que hoy.
- Lo único nuevo: la duración (`pulse_ms`, de 100 a 65000 ms) sale de la EEPROM en vez de ser fija.

### Modo sensor

- La entrada **no abre nada** y **no envía `0x12`**.
- El ATmega le informa a la SBC el estado de la entrada (presencia = LOW) con la trama nueva `0x14`:
  - en cada cambio, después del antirrebote configurado (`debounce_ms`, de 20 a 2000 ms; **200 ms** por omisión en modo sensor) **[decisión de Claude]**;
  - al recibir una configuración (`0x21`);
  - al arrancar;
  - cada 5 s, aunque no cambie (ver "Estado obsoleto").
- La SBC guarda el último estado de cada entrada. Si la salida que pide un acceso está asignada a uno o más sensores y **ninguno** reporta presencia, **no envía `0x20`** y registra el log con `allowed = 0` y motivo 18.
- **Estado desconocido** (todavía no llega ningún `0x14` desde que arrancó el daemon, o el ATmega no ha confirmado la configuración) se trata como **sin presencia** (falla cerrada) **[decisión de Claude]**.

## Protocolo UART (v2.3)

Tramas nuevas, con el mismo formato `AA CMD … CS 55` (CS es el XOR desde CMD hasta el último dato):

| CMD | Sentido | Trama | Datos |
|---|---|---|---|
| `0x14` estado de entrada | ATmega → SBC | `AA 14 II SS CS 55` | `II`: entrada (0 = IN1, 1 = IN2). `SS`: 1 = presencia (LOW), 0 = libre. Solo en modo sensor. |
| `0x21` configurar entrada | SBC → ATmega | `AA 21 II MM RR T1 T2 D1 D2 CS 55` | `MM`: 0 = botón, 1 = sensor. `RR`: salida 0–3 (en modo sensor, la salida condicionada; en modo botón se ignora y vale la fija, IN1 → 0 e IN2 → 1). `T1 T2`: duración en ms, `uint16` MSB primero (100–65000; en modo sensor se guarda igual pero no se usa). `D1 D2`: antirrebote en ms, `uint16` MSB primero (20–2000), en los dos modos. |
| `0x22` configuración de entrada | ATmega → SBC | `AA 22 II MM RR T1 T2 D1 D2 CS 55` | Lo que quedó guardado en la EEPROM. Es la respuesta a cada `0x21` y a `0x23`. |
| `0x23` leer configuración | SBC → ATmega | `AA 23 II CS 55` | Pide un `0x22` de esa entrada. |

- Una trama con un `II`, `MM`, `RR` o duración fuera de rango se descarta sin responder.
- El ATmega escribe en la EEPROM **solo si el valor cambia**, para no gastarla. Usa una firma o versión en la EEPROM: si no es válida (ATmega nuevo o firmware anterior), carga los valores por omisión, que son **modo botón, 3000 ms y antirrebote de 50 ms** (el comportamiento actual).

## Panel (daemon y web local)

- **Esquema v10:** tabla `input_settings`, con una fila por entrada:
  - `input_id` 0–1;
  - `mode` `button` o `sensor`;
  - `pulse_ms` 100–65000, 3000 por omisión;
  - `output_id` 0–3, nulo en modo botón;
  - `debounce_ms` 20–2000, 50 por omisión. Al cambiar a modo sensor, la web propone 200 si sigue en 50.

  La migración crea las dos filas en modo botón con 3000 ms. **No se sincroniza** con la nube (sin `uuid` ni triggers de `sync_outbox`). El agente manda `X-Acc-Schema: 10`; la nube trata igual a los esquemas 9 y 10.
- **Daemon:**
  - **Al arrancar y cada vez que cambia la configuración:** envía `0x21` de cada entrada y espera su `0x22`. Si el `0x22` no coincide o no llega en 2 s, reintenta hasta 3 veces y marca la entrada como **no confirmada**: firmware anterior o ATmega desconectado.
  - **Al recibir `0x14`:** actualiza el estado.
  - **Al autorizar cualquier acceso:** antes de enviar `0x20` revisa la condición de sensor de la salida. Esto incluye la operación `remote_open` del socket.
  - **Respuesta de `remote_open` cuando el sensor bloquea:** `ok = false`, `reason = 18`, `detail = "Sin presencia en el sensor"`.
  - **"Probar"** (`test_output`) no revisa el sensor.
- **Web local:** página **"Entradas"**, solo admin, junto a Salidas. Por cada entrada:
  - modo (Botón de salida / Sensor de presencia);
  - en botón, la duración en ms;
  - en los dos modos, el antirrebote en ms;
  - en sensor, la salida condicionada (por su alias o S1–S4);
  - el **estado actual**: Presencia, Libre o Desconocido;
  - si el ATmega confirmó la configuración; si no, el aviso "El ATmega no confirmó la configuración. Revisa que tenga el firmware nuevo.".

  Errores de la API en español (`{"detail": …}`).
- **Etiquetas del log:** motivo 18 "Sin presencia en el sensor" en la web local.

## Nube

- **Etiqueta del motivo** 18 "Sin presencia en el sensor" en `log-view`.
- **Motivos de rechazo:** se agrega 18 a `MOTIVOS_DENEGADA` (`cloud/src/lib/panel-commands.ts`). La apertura remota (UI y `POST /api/v1/.../open`) responde `status: "denied"`, `reason: 18` y el `detail` del panel ("Sin presencia en el sensor"). La UI de la nube muestra ese texto. Se documenta en `cloud/docs/api.md` y en el OpenAPI.

## Pruebas

- **Firmware** (sin pruebas automáticas): un procedimiento manual en `panel/README.md`. Debe cubrir:
  - duración configurada en modo botón;
  - modo sensor sin abrir ni enviar `0x12`;
  - `0x14` en cada cambio;
  - la configuración sobrevive a un reinicio.
- **Daemon (pytest):**
  - parseo de `0x14` y `0x22`, y construcción de `0x21` y `0x23` con su checksum;
  - acceso a una salida con sensor y sin presencia → motivo 18 sin `0x20`;
  - con presencia → abre;
  - estado desconocido → 18;
  - dos sensores en la misma salida, uno con presencia → abre;
  - `remote_open` bloqueado devuelve `reason` 18 y `detail`;
  - "Probar" ignora el sensor;
  - reintentos y marca de no confirmada;
  - migración v9 → v10.
- **Web local (Vitest):** el formulario de Entradas, las validaciones y el aviso de no confirmada.
- **Nube (Vitest):** el motivo 18 en `log-view` y la apertura remota con motivo 18 → `denied` con `detail`.

## Despliegue

1. Reprogramar el ATmega con el firmware nuevo.
2. Instalar el paquete del panel v10.
3. Desplegar la web de la nube cuando convenga, en cualquier orden respecto al panel.

Con el **firmware anterior** y el panel nuevo, las entradas siguen como botones de 3000 ms. Si alguien configura modo sensor, la página avisa que el ATmega no lo confirmó y la salida condicionada queda bloqueada para los accesos (falla cerrada) hasta reprogramar o volver a modo botón.

Volver a v9 exige restaurar `access_control_backup_v9.sqlite`, como en las versiones anteriores.

## Fuera de alcance

- Sincronizar la configuración de entradas con la nube.
- Más de dos entradas.
- Sensores con lógica de cierre automático o seguridad antiaplastamiento: el sensor solo condiciona la apertura.
