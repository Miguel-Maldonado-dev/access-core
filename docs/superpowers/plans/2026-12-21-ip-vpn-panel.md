# IP de la VPN del panel — plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Objetivo:** el agente del panel reporta la IP de `wg0` en cada petición y el admin la ve en la pestaña Paneles de accesscore.cloud.

**Arquitectura:** cabecera `X-Acc-Vpn-Ip` en las peticiones autenticadas del agente. `authenticateDevice` la guarda en `panels.vpn_ip`, que solo se lee con la llave secreta. La página de Paneles se la pasa a `PanelsManager` solo para el admin.

**Stack:** Python 3.9+ (httpx, pytest) en el panel; Next.js 16, Supabase (Postgres, pgTAP) y Vitest en la nube.

**Spec:** `docs/superpowers/specs/2026-12-21-ip-vpn-panel-design.md`

## Restricciones globales

- Textos en español.
- **Git:** sin commits ni `git add`/`stash`; donde el formato pide "Commit", se omite.
- **Nombres exactos:**
  - cabecera `X-Acc-Vpn-Ip`, con el valor `-` cuando no hay VPN;
  - interfaz `wg0`;
  - columna `panels.vpn_ip inet`;
  - etiqueta "IP VPN" y "—" cuando no hay.
- El código del panel debe funcionar con Python 3.9 (`typing.Optional`, sin `X | None`).
- `vpn_ip()` nunca lanza excepciones ni registra nada.
- Migración: `cd cloud && npx supabase migration new panel_vpn_ip`.
- Pruebas:
  - panel: `cd panel/backend && .venv/bin/pytest`;
  - nube: `npm test`, `npm run test:db` (falla `phones_calls` #12 por datos locales previos; se ignora), `npm run lint` y `npx next typegen && npx tsc --noEmit`.

## Puntos de revisión

1. **Agente anterior sin la cabecera:** la IP guardada no se borra. Lo prueba la tarea 1.
2. **Valor inválido o malicioso en la cabecera** (`999.1.1.1`, texto, IPv6 rara): se ignora y la petición no falla. Lo prueba la tarea 1.
3. **Técnico:** nunca recibe la IP, ni en el HTML ni por REST. Lo prueban la tarea 1 (pgTAP de privilegios) y la tarea 1 (interfaz sin mapa).
4. **Placa sin WireGuard o con `wg0` caído:** el agente manda `-` y sigue sincronizando. Lo prueba la tarea 2.
5. **Re-registro:** la IP se limpia. Lo prueba la tarea 1 (pgTAP).

---

### Tarea 1: nube

**Archivos:**
- Crear: la migración `cloud/supabase/migrations/<ts>_panel_vpn_ip.sql` y la prueba `cloud/supabase/tests/panel_vpn_ip.test.sql`.
- Modificar:
  - `cloud/src/lib/device/auth.ts`;
  - `cloud/src/app/t/[tenant]/installations/[id]/paneles/page.tsx`;
  - `cloud/src/components/panels/PanelsManager.tsx`;
  - la función de lectura en `cloud/src/lib/panels/list.ts`: agrega `listPanelVpnIpsAs(supabase, tenantId, installationId): Promise<Record<string, string>>`, que exige `requireTenantRole(tenantId, "admin")` y lee con `createAdminSupabase()` los paneles de esa instalación.
- Pruebas: Vitest junto a las de dispositivo (`cloud/tests/device/`) y `cloud/tests/ui/panels.test.tsx`.

**Interfaces:**
- Produce:
  - la columna `panels.vpn_ip`;
  - `listPanelVpnIpsAs`;
  - la prop opcional de `PanelsManager` `vpnIps?: Record<string, string>`.

- [ ] **Paso 1: escribe la prueba pgTAP.** Debe comprobar:
  - (a) `not has_column_privilege('authenticated','public.panels','vpn_ip','SELECT')`;
  - (b) `reregister_revoked_panel` deja `vpn_ip` en nulo en un panel revocado que la tenía.
- [ ] **Paso 2: escribe las pruebas de Vitest.** Todas son peticiones de dispositivo reales contra el Supabase local, siguiendo el estilo de las pruebas existentes de `authenticateDevice` o de `/api/device/v1`:
  - con `X-Acc-Vpn-Ip: 10.66.0.10` → `vpn_ip = '10.66.0.10'`;
  - luego con `-` → nulo;
  - luego sin cabecera, partiendo de un valor → se conserva;
  - con `999.1.1.1` y con `abc` → se conserva y la respuesta es 200;
  - `listPanelVpnIpsAs` da 403 a un técnico y devuelve el mapa al admin;
  - en la interfaz, el admin con `vpnIps={{[id]:'10.66.0.10'}}` ve "IP VPN: 10.66.0.10"; sin la IP en el mapa ve "IP VPN: —"; sin la prop no aparece "IP VPN".
- [ ] **Paso 3:** córrelas. Deben fallar.
- [ ] **Paso 4: implementa.**
  - Valida la IPv4 con `z.ipv4()` de zod, el mismo que ya usa el proyecto.
  - Copia `reregister_revoked_panel` de su versión vigente con la misma firma y grants, y agrega `vpn_ip = null`.
  - La página llama a `listPanelVpnIpsAs` solo si `esAdmin`, en paralelo con lo demás.
- [ ] **Paso 5:** todas las pruebas, lint y tsc en verde.
- [ ] **Paso 6: documenta.**
  - En `cloud/docs/despliegue.md`, la migración en la lista y una entrada breve (cualquier orden de despliegue es seguro).
  - Si existe un documento de la API de dispositivos en `cloud/docs/`, la cabecera nueva.

### Tarea 2: agente del panel

**Archivos:**
- Crear: `panel/backend/acceso/cloud/vpn.py`, con `vpn_ip(interface: str = "wg0") -> Optional[str]`.
- Modificar: `panel/backend/acceso/cloud/api.py` (en `_send`, solo cuando `auth` es verdadero: `headers["X-Acc-Vpn-Ip"] = vpn_ip() or "-"`).
- Pruebas: `panel/backend/tests/test_api_cloud.py` (o el archivo de pruebas de `CloudApi` que ya existe) y un archivo nuevo, `tests/test_cloud_vpn.py`.

**Interfaces:**
- Produce `vpn_ip()`. La tarea 1 solo consume la cabecera.

- [ ] **Paso 1: escribe las pruebas.**
  - `vpn_ip("noexiste0")` devuelve `None`;
  - con `fcntl.ioctl` simulado devolviendo los bytes de `10.66.0.10`, devuelve `"10.66.0.10"`;
  - con `ioctl` simulado lanzando `OSError`, devuelve `None`;
  - con `httpx.MockTransport`, una petición autenticada lleva `X-Acc-Vpn-Ip` igual al valor simulado, o `-` si es `None`;
  - una petición sin autenticación (`register`) no lleva la cabecera.
- [ ] **Paso 2:** córrelas. Deben fallar.
- [ ] **Paso 3: implementa** con `socket` y `fcntl` (`SIOCGIFADDR = 0x8915`, `struct.pack('256s', interface[:15].encode())`, la IP en `[20:24]` con `socket.inet_ntoa`). Captura `OSError` y `ValueError` y devuelve `None`.
- [ ] **Paso 4:** `.venv/bin/pytest` completo en verde.
- [ ] **Paso 5: documenta.**
  - En `panel/README.md`, sección del servicio `acceso-cloud`: una línea sobre la cabecera y la VPN.
  - En `CLAUDE.md` (Estado → nube): "**IP de la VPN del panel**", con el diseño, el plan, la migración y "cualquier orden de despliegue".
