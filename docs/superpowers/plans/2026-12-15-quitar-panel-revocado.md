# Quitar panel revocado — plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Objetivo:** el admin puede quitar un panel revocado de la pestaña Paneles. Sus logs se conservan y la purga diaria que ya existe lo borra después.

**Arquitectura:** una columna `panels.removed_at` y una RPC `remove_revoked_panel` (solo `service_role`). La función `removePanelAs` del servidor la llama con las guardas de `revokePanelAs`. `listPanelsAs` oculta los paneles quitados. La pestaña Paneles muestra un botón "Quitar" en los revocados.

**Stack:** Supabase (Postgres y pgTAP), Next.js 16 con server actions, Vitest.

**Spec:** `docs/superpowers/specs/2026-12-15-quitar-panel-revocado-design.md`

## Restricciones globales

- Todo texto de la interfaz y todo mensaje de error van en español.
- **Git:** ni Claude ni sus subagentes hacen commits. Los cambios se quedan sin confirmar en `develop`. Donde el formato pide "Commit", se omite.
- La migración se crea con `cd cloud && npx supabase migration new remove_revoked_panel`; no se inventa el nombre del archivo.
- Un `create or replace` de `public.reregister_revoked_panel` copia el cuerpo de su versión vigente (`cloud/supabase/migrations/20261124060833_orphan_panel_rows_cleanup.sql`) con la misma firma, grants y comportamiento, y solo agrega `removed_at = null`.
- Mensajes exactos:
  - 404 "El panel no existe.";
  - 409 "Solo se puede quitar un panel revocado.";
  - confirmación: "¿Quitar el panel {panel_code} de la instalación? Sus logs se conservan hasta que caduquen. Si el equipo vuelve a conectarse aparecerá como pendiente."
- Pruebas:
  - `cd cloud && npm run test:db` (pgTAP);
  - `cd cloud && npm test` (Vitest, con el Supabase local levantado);
  - además, `npm run lint` y `npx tsc --noEmit`.

## Puntos de revisión

1. **Panel revocado que se re-registra después de quitarlo:** vuelve como pendiente sin `removed_at`. Lo prueba la tarea 1 (pgTAP sobre `reregister_revoked_panel`).
2. **Quitar dos veces** (doble clic o dos admins a la vez): la segunda vez no falla y conserva la fecha. Lo prueban la tarea 1 (RPC) y la tarea 2 (`removePanelAs` dos veces).
3. **Admin de otro tenant:** recibe 404, no 403. Lo prueba la tarea 2.
4. **Los logs de un panel quitado** siguen mostrando su código en la página de logs. Lo prueba la tarea 2 (`listLogsAs` o equivalente de `src/lib/logs.ts`).
5. **La purga diaria** sigue borrando un panel quitado viejo. Lo prueba la tarea 1.

---

### Tarea 1: base de datos (columna, RPC y re-registro)

**Archivos:**
- Crear: la migración `cloud/supabase/migrations/<timestamp>_remove_revoked_panel.sql`.
- Crear: la prueba `cloud/supabase/tests/remove_revoked_panel.test.sql`, con el estilo de `revoke_panel.test.sql`.

**Interfaces:**
- Produce:
  - columna `public.panels.removed_at timestamptz null`;
  - restricción `panels_removed_status_check check (removed_at is null or status = 'revoked')`;
  - función `public.remove_revoked_panel(p_panel uuid) returns boolean`: `security invoker`, `set search_path = ''`, `execute` revocado a public, anon y authenticated, y concedido a `service_role`;
  - `public.reregister_revoked_panel(...)`, con la misma firma, que ahora también pone `removed_at = null`.

- [ ] **Paso 1: escribe la prueba pgTAP.** Debe comprobar:
  - (a) authenticated y anon no ejecutan `remove_revoked_panel`; service_role sí;
  - (b) en un panel `revoked`, devuelve true y pone `removed_at`;
  - (c) una segunda llamada devuelve true y conserva el mismo `removed_at`;
  - (d) en un panel `active` y en un `pending`, devuelve false y `removed_at` sigue nulo;
  - (e) con un uuid inexistente devuelve false;
  - (f) `update panels set removed_at = now()` sobre un panel `active` lanza `check_violation` (`throws_ok … '23514'`);
  - (g) `reregister_revoked_panel` sobre el panel quitado lo deja en `pending` con `removed_at` nulo;
  - (h) un panel revocado y quitado, con `last_seen_at` de hace 40 días y sin salidas, reglas ni vínculos, desaparece al llamar `private.purge_deleted_rows(30)`.
- [ ] **Paso 2:** corre `npm run test:db`. Debe fallar porque no existe la función.
- [ ] **Paso 3:** crea la migración y escribe en ella la columna, la restricción, la RPC y el `create or replace` de `reregister_revoked_panel`. Encabeza la migración con un comentario en español, como las demás.
- [ ] **Paso 4:** aplícala con `npx supabase migration up --local` o `db reset`. Corre `npm run test:db`: todo debe pasar, incluidas las pruebas anteriores. Revisa los advisors (MCP `get_advisors` local): no deben aparecer avisos nuevos.

### Tarea 2: servidor e interfaz

**Archivos:**
- Modificar: `cloud/src/lib/panels/claim.ts`, para agregar `removePanelAs`.
- Modificar: `cloud/src/lib/panels/list.ts`, para que con `incluirRevocados` filtre `.is("removed_at", null)`.
- Modificar: `cloud/src/app/t/[tenant]/installations/[id]/paneles/actions.ts`, para agregar `removePanel`.
- Modificar: `cloud/src/app/t/[tenant]/installations/[id]/paneles/page.tsx`, para pasar `onRemove={removePanel}`.
- Modificar: `cloud/src/components/panels/PanelsManager.tsx`, para agregar la prop `onRemove` y el botón.
- Pruebas: `cloud/tests/device/linking.test.ts` (un bloque nuevo `describe("removePanel")`) y `cloud/tests/ui/panels.test.tsx`.

**Interfaces:**
- Usa de la tarea 1 la RPC `remove_revoked_panel(p_panel)`, que devuelve boolean.
- Produce:
  - `removePanelAs(supabase: SupabaseClient, panelId: string): Promise<void>`;
  - `removePanel(panelId: string): Promise<ActionResult>`;
  - la prop de `PanelsManager` `onRemove: (panelId: string) => Promise<ActionResult>`.

- [ ] **Paso 1: escribe las pruebas Vitest de `removePanelAs`.** Deben cubrir:
  - un técnico del tenant recibe `{status: 403}`;
  - un admin de otro tenant recibe 404;
  - un id que no es uuid recibe 404;
  - un panel `active` recibe `{status: 409, message: "Solo se puede quitar un panel revocado."}`;
  - un panel revocado se quita, ya no aparece en `listPanelsAs(..., {incluirRevocados: true})` y sí aparecía antes;
  - llamarla dos veces no lanza error;
  - un log insertado para ese panel sigue saliendo en la consulta de logs de `src/lib/logs.ts` con su `panel_code`.
- [ ] **Paso 2: escribe las pruebas de interfaz de `PanelsManager`.** Deben comprobar:
  - "Quitar" aparece solo en las filas `revoked` y solo con `canAdmin`;
  - con `window.confirm` que devuelve true, se llama a `onRemove(id)`;
  - con false, no se llama.
- [ ] **Paso 3:** corre `npm test -- linking panels`. Las pruebas nuevas deben fallar.
- [ ] **Paso 4: implementa.** `removePanelAs` copia las guardas de `revokePanelAs` (busca el panel con el cliente del usuario y pide `requireTenantRole(tenant, "admin")`). Luego llama a la RPC con `createAdminSupabase()`; si devuelve false, lanza `new HttpError(409, "Solo se puede quitar un panel revocado.")`. En `PanelsManager`, el botón "Quitar" va junto al estado de los revocados, con `<span className="sr-only">{panel_code}</span>` igual que "Revocar". Pide el texto de confirmación exacto y, si sale bien, refresca la vista como lo hace revocar.
- [ ] **Paso 5:** corre `npm test`, `npm run lint` y `npx tsc --noEmit`: todo en verde.
- [ ] **Paso 6:** en `CLAUDE.md`, sección Estado, agrega una línea "**Quitar panel revocado**" con el diseño, el plan, el nombre de la migración y "primero `db push`, después la web". En `cloud/docs/despliegue.md`, agrega la migración a la lista de migraciones, si existe esa lista.
