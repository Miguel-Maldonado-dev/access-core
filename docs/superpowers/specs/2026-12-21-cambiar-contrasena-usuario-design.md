# Cambiar la contraseña de un usuario sin correo — diseño

Fecha: 2026-12-21. Alcance: solo la nube (`cloud/`).

## Por qué

Las cuentas se crean con correo y contraseña, sin invitaciones ni correos. Si un usuario olvida su contraseña, hoy no hay forma de dársela de nuevo desde la aplicación. El dueño quiere que el súper administrador y el administrador del tenant le pongan una contraseña nueva directamente, sin mandar correo.

## Decisiones del dueño

- Cambiar la contraseña desde el panel de súper admin y desde el administrador del tenant.
- Se aplica directo, sin correo.

## Decisiones de Claude (aprobadas en el chat)

- **Admin del tenant:** solo puede cambiar la contraseña de un miembro de **su** tenant que no pertenezca a ningún otro tenant y no sea súper administrador. Si no, responde 403 con "Este usuario pertenece a otra organización; pide al súper administrador que cambie su contraseña.". Sin esta regla, el admin del tenant A podría entrar al tenant B con la cuenta de un usuario compartido.
- **Súper admin:** puede cambiar la contraseña de cualquier miembro de cualquier tenant.
- Al cambiarla se **cierran las sesiones** del usuario: se borran sus filas de `auth.sessions`, y con ellas sus refresh tokens. El access token que ya tenga sigue valiendo hasta que caduque (`JWT_EXPIRY`, 1 h). Es una limitación conocida.
- No se puede cambiar la **propia** contraseña desde estas pantallas: responde 400 con "Para cambiar tu propia contraseña usa «¿Olvidaste tu contraseña?».". Así se evita cerrarse la sesión a uno mismo; se puede agregar después.
- La contraseña se valida con `parsePassword` (las mismas reglas que al dar de alta). La de Auth `weak_password` se traduce a 400 con "La contraseña es muy débil: usa letras, números y símbolos.". Nunca se registra ni se devuelve.

## Diseño

1. **Migración** con la RPC `public.auth_revoke_user_sessions(p_user uuid) returns void`: borra las filas de `auth.sessions` con ese `user_id`. Es `security definer`, con `set search_path = ''`, y solo la ejecuta `service_role` (se revoca a public, anon y authenticated).
2. **Servidor** (`cloud/src/lib/tenants/members.ts`):
   - `setMemberPasswordAs(supabase, tenantId, userId, password): Promise<void>`. Exige `requireTenantRole(tenantId, "admin")`. El usuario debe ser miembro de `tenantId`; si no, 404 "Ese usuario no es miembro del tenant.". Con la llave secreta comprueba que no tenga membresías en otros tenants y que no sea súper admin (si no, el 403 de arriba). Aplica la regla de la propia contraseña, luego `admin.auth.admin.updateUserById(userId, { password })` y después la RPC.
   - `setUserPasswordAsPlatformAdmin(supabase, tenantId, userId, password): Promise<void>`. Exige `requirePlatformAdmin`. El usuario debe ser miembro de `tenantId` (404 si no). Aplica la regla de la propia contraseña, cambia la contraseña y cierra las sesiones.
   - `listTenantMembersAsPlatformAdmin(supabase, tenantId): Promise<TenantMember[]>`: exige `requirePlatformAdmin`; lee con la llave secreta y devuelve lo mismo que `listMembersAs`.
3. **Server actions:**
   - `setMemberPassword(tenantId, userId, password, confirm)` en `t/[tenant]/users/actions.ts`;
   - `setUserPassword(tenantId, userId, password, confirm)` y `listTenantMembers(tenantId)` en `admin/tenants/actions.ts`;
   - si la contraseña y su confirmación no coinciden, responden "Las contraseñas no coinciden." sin llamar al servidor.
4. **Interfaz:**
   - **Usuarios del tenant** (`MembersManager`): botón "Cambiar contraseña" por miembro, salvo en el propio usuario. Abre un formulario en línea con `PasswordFields` (contraseña y confirmación), "Guardar" y "Cancelar". Al guardar muestra "Contraseña actualizada. Se cerraron las sesiones de {correo}.".
   - **Súper admin** (`TenantsAdmin`): botón "Usuarios" por tenant que despliega sus miembros (correo y rol) con el mismo "Cambiar contraseña".

## Pruebas

- **pgTAP:** solo `service_role` ejecuta `auth_revoke_user_sessions`; la RPC borra las sesiones de ese usuario y no las de otro.
- **Vitest (servidor):**
  - el admin del tenant cambia la contraseña de un miembro exclusivo y el usuario puede iniciar sesión con la nueva;
  - un técnico recibe 403;
  - un miembro de otro tenant recibe 404;
  - un usuario que también está en otro tenant recibe 403 con el mensaje;
  - cambiar la propia contraseña responde 400;
  - una contraseña corta responde 400;
  - las sesiones del usuario quedan cerradas;
  - el súper admin cambia la de un usuario de varios tenants;
  - un no súper admin recibe 403 en las funciones de plataforma.
- **Vitest (interfaz):** el botón no aparece para el propio usuario; si la confirmación no coincide, no se llama a la acción; el aviso de éxito.

## Despliegue

Migración nueva, sin variables de entorno. Primero la base (en prod, el self-hosted) y después la web.

## Fuera de alcance

Cambiar la propia contraseña; obligar a cambiarla en el siguiente inicio de sesión; la API pública.
