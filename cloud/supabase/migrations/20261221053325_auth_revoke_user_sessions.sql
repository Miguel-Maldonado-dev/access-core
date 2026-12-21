-- auth_revoke_user_sessions: cierra todas las sesiones de un usuario de Auth tras cambiarle
-- la contraseña sin correo. Borrar auth.sessions elimina en cascada sus refresh tokens;
-- Los JWT ya emitidos (access tokens) siguen valiendo hasta que expiran (JWT_EXPIRY); esto solo impide renovarlos.
-- Va en public porque PostgREST no expone `private`; EXECUTE solo para service_role.
create function public.auth_revoke_user_sessions(p_user uuid)
returns void
language sql
security definer
set search_path = ''
as $$
  delete from auth.sessions where user_id = p_user;
$$;

revoke execute on function public.auth_revoke_user_sessions(uuid) from public, anon, authenticated;
grant execute on function public.auth_revoke_user_sessions(uuid) to service_role;
