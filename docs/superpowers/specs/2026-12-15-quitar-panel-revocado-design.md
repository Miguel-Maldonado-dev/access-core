# Quitar un panel revocado de la instalación — diseño

Fecha: 2026-12-15. Alcance: solo la nube (`cloud/`). El paquete del panel no cambia.

## Por qué

Hoy, un panel revocado sigue apareciendo en la pestaña **Paneles** de su instalación, con el estado "Revocado", hasta que el equipo vuelve a conectarse y se registra como pendiente. Si el panel no va a volver (por ejemplo, porque se dañó su memoria SD y la placa nueva se registra con otro `panel_code`), la fila se queda ahí y estorba. El dueño quiere poder quitarla.

## Decisiones del dueño

- Se pueden quitar de la instalación los paneles revocados que ya no van a conectarse.
- Los logs de un panel quitado **se conservan** hasta que caduquen por la retención de 30 días, o hasta que se use "Borrar logs".

## Lo que ya existe (no cambia)

- `revoke_panel` borra (lógicamente) las salidas, reglas y vínculos de botones del panel y expira sus órdenes pendientes. Conserva la fila de `panels`, con su `installation_id`.
- La API pública (`GET .../panels`) y los selectores de paneles (reglas, controles, Probar, etc.) ya omiten los revocados con `listPanelsAs`. Solo la pestaña Paneles los pide con `incluirRevocados: true`.
- La página de logs carga el `panel_code` de **todos** los paneles de la instalación, sin filtrar por estado. Un panel quitado seguirá mostrando su código en sus logs y en el filtro.
- El trabajo diario `deleted-rows-purge` (`private.purge_deleted_rows(30)`) ya borra físicamente los paneles revocados sin actividad desde hace más de 30 días y sin filas que dependan de ellos, y la cascada se lleva sus logs. Por eso **no hace falta un trabajo nuevo**: un panel quitado desaparece de la base por ese camino.
- Si un panel revocado vuelve a conectarse, `public.reregister_revoked_panel` lo pasa a `pending` y le quita la instalación.

## Diseño

1. **Columna** `panels.removed_at timestamptz` (nula por omisión). Restricción: `removed_at is null or status = 'revoked'`.
2. **RPC** `public.remove_revoked_panel(p_panel uuid) returns boolean`, solo para `service_role`. Si el panel está en `revoked`, pone `removed_at = now()` y devuelve `true`. Es idempotente: si ya estaba quitado, conserva la fecha original y también devuelve `true`. Si el panel no existe o no está revocado, devuelve `false`.
3. **Re-registro:** `public.reregister_revoked_panel` también pone `removed_at = null`, porque un panel quitado que vuelve a conectarse se comporta igual que hoy y aparece como pendiente para reclamarlo.
4. **Servidor:** `removePanelAs(supabase, panelId)` en `cloud/src/lib/panels/claim.ts`, con las mismas guardas que `revokePanelAs`:
   - id inválido, panel inexistente o no visible: 404 "El panel no existe.";
   - el usuario no es `admin` del tenant: el error de rol habitual;
   - el panel no está revocado: 409 "Solo se puede quitar un panel revocado.". La RPC devuelve `false` y el servidor responde con ese error.

   Server action `removePanel(panelId)` en `paneles/actions.ts`.
5. **Lista:** `listPanelsAs` con `incluirRevocados` omite los paneles con `removed_at` (`.is("removed_at", null)`). Sin `incluirRevocados` no cambia.
6. **Interfaz** (`PanelsManager`): en cada panel **revocado**, y solo para el admin, un botón **"Quitar"** junto al estado. Pide confirmación con el texto: "¿Quitar el panel PNL-XXXX-XXXX de la instalación? Sus logs se conservan hasta que caduquen. Si el equipo vuelve a conectarse aparecerá como pendiente." Al confirmar, el panel desaparece de la lista.
7. La API pública no cambia, porque ya no lista los revocados. Tampoco se agrega una ruta para quitar paneles **[decisión de Claude]**.

## Pruebas

- **pgTAP:**
  - `remove_revoked_panel` en un panel revocado pone `removed_at` y devuelve `true`; repetirla conserva la fecha;
  - en un panel activo o pendiente, o con un id inexistente, devuelve `false` y no cambia nada;
  - la restricción impide `removed_at` en un panel que no está revocado;
  - `reregister_revoked_panel` limpia `removed_at`;
  - `authenticated` y `anon` no pueden ejecutar la RPC;
  - la purga diaria sigue borrando un panel quitado que cumple sus condiciones.
- **Vitest:**
  - `removePanelAs`: 404, error de rol para un técnico, 409 para un panel activo, y éxito;
  - `listPanelsAs` con `incluirRevocados` no devuelve el panel quitado;
  - los logs del panel quitado siguen saliendo con su código;
  - `PanelsManager` muestra "Quitar" solo en los revocados y solo al admin, y llama a `onRemove` después de confirmar.

## Despliegue

Migración nueva, sin variables de entorno. Primero `db push` y después el despliegue de la web (VPS por push a `main`). La web vieja con la base nueva sigue funcionando: ignora la columna nueva.

## Fuera de alcance

- Quitar paneles que no están revocados.
- Borrar los logs al quitar el panel.
- "Restaurar" un panel quitado: no tiene sentido, porque el panel sigue revocado. Si el equipo vuelve, se reclama otra vez.
