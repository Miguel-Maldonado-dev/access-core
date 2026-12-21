# IP de la VPN de cada panel en accesscore.cloud — diseño

Fecha: 2026-12-21. Alcance: la nube (`cloud/`) y el agente del panel (`panel/backend/acceso/cloud`).

## Por qué

Los paneles en campo se conectan a una VPN de soporte (WireGuard, red `10.66.0.0/24`, servidor en la VPS de EMQX). Para entrar a uno hay que saber su IP en esa red. El dueño quiere verla en accesscore.cloud, en la pestaña **Paneles**, y que se obtenga sola.

## Decisiones del dueño

- La ve el **admin** del tenant en la pestaña Paneles.
- Se obtiene **automáticamente**: la reporta el panel.

## Decisiones de Claude (aprobadas en el chat)

- **El técnico no la ve:** es un dato de soporte. La columna no se concede a `authenticated`; la página la lee con la llave secreta solo cuando el usuario es admin.
- **La API pública no la expone.**
- **Se borra al re-registrar el panel** (`reregister_revoked_panel`), para no confundirla con la de otro equipo.
- **El admin no la edita:** solo la ve.
- **Solo la IP:** el agente corre sin root y no puede saber si el túnel está conectado en este momento, así que no se muestra el estado de la conexión.

## Diseño

### Panel (agente `acceso-cloud`)

- Una función `vpn_ip() -> Optional[str]` (en `acceso/cloud/`) devuelve la IPv4 de la interfaz `wg0`, o `None` si no existe o no tiene dirección. La obtiene con `ioctl(SIOCGIFADDR)`, sin subprocesos ni root, y nunca lanza excepciones.
- `CloudApi._send` agrega a **toda petición autenticada** la cabecera `X-Acc-Vpn-Ip`: la IPv4 si la hay, o `-` si no hay VPN.
- No hay variables de entorno nuevas ni cambios en el esquema local, y el protocolo UART no cambia.

### Nube

- **Migración:** columna `panels.vpn_ip inet` (nula por omisión), sin conceder a `authenticated`. `create or replace` de `public.reregister_revoked_panel`, tomando su versión vigente (la de `20261215230345_remove_revoked_panel.sql`) y agregando `vpn_ip = null`.
- **`authenticateDevice`** (`cloud/src/lib/device/auth.ts`), en el mismo `update` de `last_seen_at`:
  - con la cabecera y una IPv4 válida, guarda `vpn_ip`;
  - con la cabecera vacía o igual a `-`, pone `vpn_ip = null`;
  - **sin la cabecera** (agentes anteriores), no toca `vpn_ip`;
  - con un valor inválido, lo ignora (no lo toca) y no falla la petición.
- **Pestaña Paneles:** si el usuario es admin, la página lee `id, vpn_ip` de los paneles de la instalación con la llave secreta, después de `requireTenantRole(..., "admin")`. `PanelsManager` recibe un mapa opcional `vpnIps: Record<string, string>` y, solo para el admin, muestra en cada panel "IP VPN: 10.66.0.10", o "IP VPN: —" si no tiene. El técnico no ve nada nuevo.

## Pruebas

- **Panel (pytest):**
  - `vpn_ip()` devuelve `None` si no existe la interfaz (se simula el `ioctl` con un error);
  - `_send` agrega `X-Acc-Vpn-Ip` con la IP o con `-` en las peticiones autenticadas, y no la agrega en las que no lo son.
- **Nube (Vitest):**
  - con la cabecera `10.66.0.10`, `authenticateDevice` guarda `vpn_ip`;
  - con `-`, la borra;
  - sin cabecera, la conserva;
  - con `999.1.1.1` u otro texto, la conserva y la petición sigue sirviendo.
- **Nube (pgTAP):** `authenticated` no tiene `SELECT` sobre `panels.vpn_ip`; `reregister_revoked_panel` la limpia.
- **Interfaz:** el admin ve "IP VPN" con la IP o "—"; sin el mapa (técnico) no aparece.

## Despliegue

1. Migración en prod (self-hosted, por túnel) y en dev. Después, la web (push a `main`).
2. Paquete nuevo del panel e instalación en `ac-grutas-iii-01` (por la VPN).

Cualquier orden es seguro: la nube vieja ignora la cabecera nueva, y la nube nueva no toca `vpn_ip` si el agente no la manda.

## Fuera de alcance

- Estado de conexión de la VPN.
- Edición manual.
- Mostrarla al técnico o en la API pública.
