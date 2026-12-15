-- Pruebas de quitar un panel revocado: public.remove_revoked_panel, la restricción
-- panels_removed_status_check, reregister_revoked_panel y la purga diaria.
-- Corren con `supabase test db`. Como postgres, auth.uid() es nulo (escritura del servidor).
begin;
select plan(17);

select ok(not has_function_privilege('authenticated', 'public.remove_revoked_panel(uuid)', 'EXECUTE')
          and not has_function_privilege('anon', 'public.remove_revoked_panel(uuid)', 'EXECUTE'),
  'authenticated y anon no ejecutan remove_revoked_panel');
select ok(has_function_privilege('service_role', 'public.remove_revoked_panel(uuid)', 'EXECUTE'),
  'service_role ejecuta remove_revoked_panel');

select ok(has_column_privilege('authenticated', 'public.panels', 'removed_at', 'SELECT'),
  'authenticated lee panels.removed_at');
select ok(not has_column_privilege('authenticated', 'public.panels', 'removed_at', 'UPDATE'),
  'authenticated no actualiza panels.removed_at');
select ok(not has_column_privilege('authenticated', 'public.panels', 'removed_at', 'INSERT'),
  'authenticated no inserta panels.removed_at');

insert into public.tenants (id, name) values ('11000000-0000-0000-0000-0000000000a1', 'Tenant Q');
insert into public.installations (id, tenant_id, name) values
  ('21000000-0000-0000-0000-0000000000a1', '11000000-0000-0000-0000-0000000000a1', 'Fracc Q');
insert into public.panels (id, panel_code, panel_secret_hash, device_token_hash, installation_id, status) values
  ('c1000000-0000-0000-0000-0000000000a1', 'PNL-QQQQ-00A1', repeat('2', 64), null,
   '21000000-0000-0000-0000-0000000000a1', 'revoked'),
  ('c1000000-0000-0000-0000-0000000000a2', 'PNL-QQQQ-00A2', repeat('3', 64), repeat('4', 64),
   '21000000-0000-0000-0000-0000000000a1', 'active'),
  ('c1000000-0000-0000-0000-0000000000a3', 'PNL-QQQQ-00A3', repeat('5', 64), null,
   null, 'pending');

-- (b) revocado: true y pone removed_at
select ok(public.remove_revoked_panel('c1000000-0000-0000-0000-0000000000a1'),
  'en un panel revocado devuelve true');
select ok((select removed_at is not null from public.panels where id = 'c1000000-0000-0000-0000-0000000000a1'),
  'el panel revocado queda con removed_at');

-- (c) segunda llamada: true y conserva la fecha
update public.panels set removed_at = now() - interval '1 day' where id = 'c1000000-0000-0000-0000-0000000000a1';
create temp table fecha_quitado as
  select removed_at from public.panels where id = 'c1000000-0000-0000-0000-0000000000a1';
select ok(public.remove_revoked_panel('c1000000-0000-0000-0000-0000000000a1'),
  'quitar de nuevo devuelve true');
select ok((select p.removed_at = f.removed_at and p.removed_at < now() - interval '23 hours'
             from public.panels p, fecha_quitado f
            where p.id = 'c1000000-0000-0000-0000-0000000000a1'),
  'quitar de nuevo conserva la fecha');

-- (d) activo y pendiente: false y removed_at nulo
select ok(not public.remove_revoked_panel('c1000000-0000-0000-0000-0000000000a2'),
  'en un panel activo devuelve false');
select ok(not public.remove_revoked_panel('c1000000-0000-0000-0000-0000000000a3'),
  'en un panel pendiente devuelve false');
select is((select count(*)::int from public.panels
            where id in ('c1000000-0000-0000-0000-0000000000a2', 'c1000000-0000-0000-0000-0000000000a3')
              and removed_at is not null), 0,
  'el activo y el pendiente conservan removed_at nulo');

-- (e) inexistente
select ok(not public.remove_revoked_panel('c1000000-0000-0000-0000-0000000000ff'),
  'un panel inexistente devuelve false');

-- (f) la restricción
select throws_ok(
  $$update public.panels set removed_at = now() where id = 'c1000000-0000-0000-0000-0000000000a2'$$,
  '23514', null, 'solo un panel revocado puede tener removed_at');

-- (g) re-registro
select ok(public.reregister_revoked_panel('c1000000-0000-0000-0000-0000000000a1', repeat('9', 64), '1.0', 9),
  'reregister_revoked_panel devuelve true sobre el panel quitado');
select results_eq(
  $$select status, removed_at is null from public.panels where id = 'c1000000-0000-0000-0000-0000000000a1'$$,
  $$values ('pending'::text, true)$$,
  'el panel re-registrado queda pendiente y sin removed_at');

-- (h) la purga diaria borra un panel quitado viejo
insert into public.panels (id, panel_code, panel_secret_hash, installation_id, status, removed_at, last_seen_at)
values ('c1000000-0000-0000-0000-0000000000a4', 'PNL-QQQQ-00A4', repeat('6', 64),
        '21000000-0000-0000-0000-0000000000a1', 'revoked', now() - interval '41 days',
        now() - interval '40 days');
select private.purge_deleted_rows(30);
select is((select count(*)::int from public.panels where id = 'c1000000-0000-0000-0000-0000000000a4'), 0,
  'la purga diaria borra un panel quitado con 40 días sin actividad');

select * from finish();
rollback;
