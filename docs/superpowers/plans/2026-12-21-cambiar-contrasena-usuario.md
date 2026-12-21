# Cambiar contraseña de usuario sin correo — plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Objetivo:** que el admin del tenant y el súper admin pongan una contraseña nueva a un usuario directamente, sin correo, y que se cierren sus sesiones.

**Arquitectura:** una RPC `auth_revoke_user_sessions` (solo `service_role`) borra las sesiones. Hay tres funciones de servidor en `members.ts`: dos cambian la contraseña con `auth.admin.updateUserById` y llaman a la RPC, y la tercera lista los miembros para el súper admin. Server actions y botones en `MembersManager` y `TenantsAdmin`.

**Stack:** Supabase (Postgres, pgTAP y Auth Admin), Next.js 16 con server actions, Vitest.

**Spec:** `docs/superpowers/specs/2026-12-21-cambiar-contrasena-usuario-design.md`

## Restricciones globales

- Toda la interfaz y todos los errores van en español. Errores de la API: `HttpError(status, texto)`.
- **Git:** sin commits ni `git add`/`stash`. Los cambios quedan sin confirmar. Donde el formato pide "Commit", se omite.
- La migración se crea con `cd cloud && npx supabase migration new auth_revoke_user_sessions`.
- Mensajes exactos:
  - 403 "Este usuario pertenece a otra organización; pide al súper administrador que cambie su contraseña.";
  - 404 "Ese usuario no es miembro del tenant." (es la constante `NO_ES_MIEMBRO` que ya existe);
  - 400 "Para cambiar tu propia contraseña usa «¿Olvidaste tu contraseña?».";
  - 400 "La contraseña es muy débil: usa letras, números y símbolos.";
  - "Las contraseñas no coinciden.";
  - éxito: "Contraseña actualizada. Se cerraron las sesiones de {correo}.".
- La contraseña nunca se registra, nunca se devuelve y nunca aparece en un mensaje de error.
- Pruebas:
  - `cd cloud && npm run test:db`. Hoy falla `phones_calls` #12 por datos sobrantes de la base local; no es de este cambio;
  - `npm test`, `npm run lint` y `npx next typegen && npx tsc --noEmit`.

## Puntos de revisión

1. **Usuario compartido entre tenants:** el admin del tenant recibe 403, el súper admin sí puede. Lo prueba la tarea 1.
2. **userId con formato inválido o de otro tenant:** 404, sin revelar si existe. Lo prueba la tarea 1.
3. **El propio usuario:** 400 en el servidor y botón oculto en la interfaz. Lo prueban las tareas 1 y 2.
4. **Las sesiones se cierran** al cambiar la contraseña, y la nueva contraseña permite entrar. Lo prueba la tarea 1.
5. **Contraseña y confirmación distintas:** no se llama al servidor. Lo prueba la tarea 2.

---

### Tarea 1: base de datos y servidor

**Archivos:**
- Crear: la migración `cloud/supabase/migrations/<timestamp>_auth_revoke_user_sessions.sql` y la prueba `cloud/supabase/tests/auth_revoke_user_sessions.test.sql`.
- Modificar: `cloud/src/lib/tenants/members.ts`.
- Pruebas: un archivo nuevo, `cloud/tests/device/member-password.test.ts`, que sigue el estilo y los ayudantes de `tests/device/linking.test.ts` o `tests/*/tenant-management.test.ts` para crear usuarios y tenants.

**Interfaces que produce:**
- la RPC `public.auth_revoke_user_sessions(p_user uuid) returns void`: `security definer`, `set search_path = ''`, borra `auth.sessions` con ese `user_id`, y solo la ejecuta `service_role`;
- `setMemberPasswordAs(supabase: SupabaseClient, tenantId: string, userId: string, password: string): Promise<void>`;
- `setUserPasswordAsPlatformAdmin(supabase: SupabaseClient, tenantId: string, userId: string, password: string): Promise<void>`;
- `listTenantMembersAsPlatformAdmin(supabase: SupabaseClient, tenantId: string): Promise<TenantMember[]>`.

- [ ] **Paso 1: escribe la prueba pgTAP.** Debe comprobar:
  - (a) anon y authenticated no ejecutan la RPC y service_role sí;
  - (b) con dos usuarios de Auth con una sesión cada uno, la RPC sobre el primero deja 0 sesiones del primero y 1 del segundo.
- [ ] **Paso 2: escribe las pruebas de Vitest.** Deben cubrir:
  - el admin del tenant cambia la contraseña de un miembro exclusivo, y `signInWithPassword` funciona con la nueva y falla con la anterior;
  - un técnico del mismo tenant recibe `{status: 403}`;
  - un userId que no es miembro del tenant recibe 404 con `NO_ES_MIEMBRO`, igual que un id que no es uuid;
  - un miembro que también está en otro tenant recibe 403 con el mensaje exacto, y su contraseña no cambia;
  - un miembro que es súper admin recibe el mismo 403;
  - con el propio userId responde 400 con el mensaje;
  - una contraseña de 3 caracteres responde 400;
  - después del cambio, `auth.sessions` del usuario queda en 0 (se verifica con la llave secreta o con una consulta SQL de ayuda);
  - `setUserPasswordAsPlatformAdmin` funciona sobre un usuario de dos tenants;
  - un usuario que no es súper admin recibe 403 en `setUserPasswordAsPlatformAdmin` y en `listTenantMembersAsPlatformAdmin`;
  - `listTenantMembersAsPlatformAdmin` devuelve los correos y roles del tenant.
- [ ] **Paso 3:** corre las pruebas. Deben fallar.
- [ ] **Paso 4: implementa.** Usa `createAdminSupabase()` para las membresías de todos los tenants, `isPlatformAdmin`, `updateUserById` (traduce `weak_password`) y la RPC. Valida la contraseña con `parsePassword` antes de cualquier cambio. El orden es: guardas, validación, cambio de contraseña y cierre de sesiones.
- [ ] **Paso 5:** `npm run test:db` y `npm test` en verde (salvo `phones_calls` #12).

### Tarea 2: server actions e interfaz

**Archivos:**
- Modificar: `cloud/src/app/t/[tenant]/users/actions.ts` y su `page.tsx`, `cloud/src/components/members/MembersManager.tsx`, `cloud/src/app/admin/tenants/actions.ts` y su `page.tsx`, y `cloud/src/components/tenants/TenantsAdmin.tsx`.
- Pruebas: `cloud/tests/ui/` (las pruebas existentes de `MembersManager` y `tests/ui/tenants.test.tsx`).

**Interfaces:**
- Usa las tres funciones de la tarea 1.
- Produce:
  - `setMemberPassword(tenantId: string, userId: string, password: string, confirm: string): Promise<ActionResult>`;
  - `setUserPassword(tenantId: string, userId: string, password: string, confirm: string): Promise<ActionResult>`;
  - `listTenantMembers(tenantId: string): Promise<ActionResult<TenantMember[]>>`.

  Las tres validan con zod como las demás acciones (`texto` de máximo 200 caracteres para las contraseñas). Si `password !== confirm`, devuelven el error "Las contraseñas no coinciden." sin llamar al servidor.

- [ ] **Paso 1: escribe las pruebas de interfaz.** Deben comprobar:
  - "Cambiar contraseña" aparece en cada miembro salvo el usuario actual;
  - al enviar, llama a `onSetPassword(userId, pw, confirm)` y muestra el aviso de éxito con el correo;
  - un error del servidor se muestra;
  - en `TenantsAdmin`, "Usuarios" carga los miembros con `onListMembers` y cada uno tiene "Cambiar contraseña".
- [ ] **Paso 2:** córrelas. Deben fallar.
- [ ] **Paso 3: implementa.**
  - El formulario va en línea y usa el componente `PasswordFields` que ya existe.
  - Para no mostrar el botón en el propio usuario, la página le pasa a `MembersManager` el `currentUserId` (de `requireTenantRole`).
  - Usa las mismas clases y patrones de botones y avisos que esos componentes.
- [ ] **Paso 4:** `npm test`, `npm run lint` y `npx tsc --noEmit` en verde.
- [ ] **Paso 5: documenta.**
  - En `CLAUDE.md` (Estado → nube), una línea: "**Cambiar contraseña sin correo**", con el diseño, el plan, la migración y "primero la base, después la web".
  - En `cloud/docs/despliegue.md`, agrega la migración a la lista, como se hizo con `remove_revoked_panel`. La web vive en la VPS: el despliegue es un push a `main`.
