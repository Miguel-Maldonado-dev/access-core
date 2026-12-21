-- Pruebas de auth_revoke_user_sessions: permisos y alcance (solo las sesiones del usuario dado).
begin;
select plan(7);

insert into auth.users (id, instance_id, aud, role, email, email_confirmed_at) values
  ('00000000-0000-0000-0000-0000000000e1', '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'sesion-e1@test.local', now()),
  ('00000000-0000-0000-0000-0000000000e2', '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'sesion-e2@test.local', now());
insert into auth.sessions (id, user_id) values
  ('20000000-0000-0000-0000-0000000000e1', '00000000-0000-0000-0000-0000000000e1'),
  ('20000000-0000-0000-0000-0000000000e2', '00000000-0000-0000-0000-0000000000e2');

select is(has_function_privilege('anon', 'public.auth_revoke_user_sessions(uuid)', 'execute'), false,
  'anon no ejecuta la RPC');
select is(has_function_privilege('authenticated', 'public.auth_revoke_user_sessions(uuid)', 'execute'), false,
  'authenticated no ejecuta la RPC');
select is(has_function_privilege('service_role', 'public.auth_revoke_user_sessions(uuid)', 'execute'), true,
  'service_role ejecuta la RPC');
select is((select prosecdef from pg_proc where oid = 'public.auth_revoke_user_sessions(uuid)'::regprocedure),
  true, 'es security definer');

select public.auth_revoke_user_sessions('00000000-0000-0000-0000-0000000000e1');

select is((select count(*)::int from auth.sessions where user_id = '00000000-0000-0000-0000-0000000000e1'),
  0, 'el usuario 1 queda sin sesiones');
select is((select count(*)::int from auth.sessions where user_id = '00000000-0000-0000-0000-0000000000e2'),
  1, 'el usuario 2 conserva su sesión');
select lives_ok($$select public.auth_revoke_user_sessions('00000000-0000-0000-0000-0000000000ff')$$,
  'un usuario sin sesiones no falla');

select * from finish();
rollback;
