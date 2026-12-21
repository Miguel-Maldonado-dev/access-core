import "server-only";
import { requireInstallationAccess } from "@/lib/access-data";
import type { DataClient } from "@/lib/auth/guards";
import { createAdminSupabase } from "@/lib/supabase/admin";
import type { PanelRow } from "@/lib/panels/view";

/**
 * Paneles de una instalación del tenant (columnas no secretas), por código. 404 si no es del
 * tenant. Los revocados se omiten salvo con `incluirRevocados` (solo la pestaña Paneles, para
 * que el admin vea lo que revocó). Los quitados (`removed_at`) nunca se listan.
 */
export async function listPanelsAs(
  client: DataClient,
  tenantId: string,
  installationId: string,
  { incluirRevocados = false }: { incluirRevocados?: boolean } = {},
): Promise<PanelRow[]> {
  const { supabase: cliente } = await requireInstallationAccess(client, tenantId, installationId, "tecnico");
  let consulta = cliente
    .from("panels")
    .select("id, panel_code, status, online, last_sync_at, synced_revision, software_version, sync_blocked")
    .eq("installation_id", installationId);
  consulta = incluirRevocados ? consulta.is("removed_at", null) : consulta.neq("status", "revoked");
  const { data, error } = await consulta.order("panel_code");
  if (error) throw error;
  return data as PanelRow[];
}

/**
 * IP de la VPN de los paneles de una instalación, por id de panel (solo los que la tienen).
 * Solo `admin` del tenant (403 a un técnico); la columna no es legible con la sesión del usuario,
 * así que se lee con la llave secreta tras comprobar el rol (`requireInstallationAccess` exige `admin`) y que la instalación sea del tenant.
 */
export async function listPanelVpnIpsAs(
  client: DataClient,
  tenantId: string,
  installationId: string,
): Promise<Record<string, string>> {
  await requireInstallationAccess(client, tenantId, installationId, "admin");
  const { data, error } = await createAdminSupabase()
    .from("panels")
    .select("id, vpn_ip")
    .eq("installation_id", installationId)
    .not("vpn_ip", "is", null);
  if (error) throw error;
  return Object.fromEntries((data as { id: string; vpn_ip: string }[]).map((p) => [p.id, p.vpn_ip]));
}
