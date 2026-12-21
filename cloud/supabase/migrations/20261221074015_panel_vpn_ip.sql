-- IP de la VPN (wg0) del panel, que el agente reporta en la cabecera X-Acc-Vpn-Ip.
--
-- * panels.vpn_ip: solo la lee la llave secreta (la web la pide con createAdminSupabase solo
--   para el admin). No se concede SELECT a authenticated: un técnico nunca la ve, ni por REST.
-- * public.reregister_revoked_panel(...): igual que antes y además limpia vpn_ip.

alter table public.panels add column vpn_ip inet;

create or replace function public.reregister_revoked_panel(
  p_panel uuid,
  p_claim_code_hash text,
  p_software_version text,
  p_schema_version int
)
returns boolean
language plpgsql
volatile
set search_path = ''
as $$
begin
  perform 1 from public.panels p where p.id = p_panel and p.status = 'revoked' for update;
  if not found then
    return false;
  end if;
  -- Antes de quitar la instalación: lo que el panel dejó vivo allá se borra.
  perform private.cleanup_revoked_panel(p_panel);
  update public.panels p
     set status = 'pending',
         installation_id = null,
         claim_code_hash = p_claim_code_hash,
         device_token_hash = null,
         online = false,
         synced_revision = 0,
         last_sync_at = null,
         sync_blocked = null,
         confirm_deletions_until = null,
         removed_at = null,
         vpn_ip = null,
         software_version = p_software_version,
         schema_version = p_schema_version
   where p.id = p_panel;
  return true;
end;
$$;

revoke execute on function public.reregister_revoked_panel(uuid, text, text, int) from public, anon, authenticated;
grant execute on function public.reregister_revoked_panel(uuid, text, text, int) to service_role;
