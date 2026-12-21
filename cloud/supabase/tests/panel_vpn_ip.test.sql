-- Pruebas de panels.vpn_ip: privilegios por columna y limpieza en reregister_revoked_panel.
-- Corren con `supabase test db`.
begin;
select plan(4);

select ok(not has_column_privilege('authenticated', 'public.panels', 'vpn_ip', 'SELECT'),
  'authenticated no lee panels.vpn_ip');
select ok(not has_column_privilege('anon', 'public.panels', 'vpn_ip', 'SELECT'),
  'anon no lee panels.vpn_ip');
select ok(not has_column_privilege('authenticated', 'public.panels', 'vpn_ip', 'UPDATE')
          and not has_column_privilege('authenticated', 'public.panels', 'vpn_ip', 'INSERT'),
  'authenticated no escribe panels.vpn_ip');

insert into public.tenants (id, name) values ('11000000-0000-0000-0000-0000000000b1', 'Tenant V');
insert into public.installations (id, tenant_id, name) values
  ('21000000-0000-0000-0000-0000000000b1', '11000000-0000-0000-0000-0000000000b1', 'Fracc V');
insert into public.panels (id, panel_code, panel_secret_hash, device_token_hash, installation_id, status, vpn_ip) values
  ('c1000000-0000-0000-0000-0000000000b1', 'PNL-VVVV-00B1', repeat('2', 64), null,
   '21000000-0000-0000-0000-0000000000b1', 'revoked', '10.66.0.10');

select public.reregister_revoked_panel('c1000000-0000-0000-0000-0000000000b1', repeat('9', 64), '1.0', 9);
select ok((select vpn_ip is null and status = 'pending' from public.panels
            where id = 'c1000000-0000-0000-0000-0000000000b1'),
  'reregister_revoked_panel deja vpn_ip en nulo');

select * from finish();
rollback;
