-- Quitar un panel revocado de la pestaña Paneles.
--
-- * panels.removed_at: marca de "quitado". Solo un panel revocado puede tenerla
--   (panels_removed_status_check). La interfaz oculta los paneles quitados; sus logs se
--   conservan y la purga diaria (private.purge_deleted_rows) los borra al caducar.
-- * public.remove_revoked_panel(p_panel): pone removed_at en un panel revocado. Es idempotente
--   (si ya estaba quitado conserva la fecha) y devuelve false si el panel no existe o no está
--   revocado. Solo la ejecuta service_role.
-- * public.reregister_revoked_panel(...): igual que antes, y además limpia removed_at, de modo
--   que un equipo quitado que vuelve a conectarse reaparece como pendiente.

alter table public.panels add column removed_at timestamptz;

alter table public.panels
  add constraint panels_removed_status_check check (removed_at is null or status = 'revoked');

-- La web filtra por removed_at con el cliente del usuario (grants por columna en panels).
grant select (removed_at) on public.panels to authenticated;

create function public.remove_revoked_panel(p_panel uuid)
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
  update public.panels p
     set removed_at = coalesce(p.removed_at, now())
   where p.id = p_panel;
  return true;
end;
$$;

revoke execute on function public.remove_revoked_panel(uuid) from public, anon, authenticated;
grant execute on function public.remove_revoked_panel(uuid) to service_role;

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
         software_version = p_software_version,
         schema_version = p_schema_version
   where p.id = p_panel;
  return true;
end;
$$;

revoke execute on function public.reregister_revoked_panel(uuid, text, text, int) from public, anon, authenticated;
grant execute on function public.reregister_revoked_panel(uuid, text, text, int) to service_role;
