import { createHash, randomBytes, randomUUID } from "node:crypto";
import type { SupabaseClient } from "@supabase/supabase-js";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { vpnIpFrom } from "@/lib/device/auth";
import { GET as linkState } from "@/app/api/device/v1/link-state/route";
import { listPanelVpnIpsAs } from "@/lib/panels/list";
import { createLocalUser, localAdmin, requireLocalSupabase, signInLocal } from "../helpers/supabase-local";

// Integración contra el Supabase LOCAL: la cabecera X-Acc-Vpn-Ip de las peticiones del
// agente se guarda en panels.vpn_ip (authenticateDevice) y solo el admin la lee.

const CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ";
const sha256 = (s: string) => createHash("sha256").update(s).digest("hex");
const base32 = (n: number) => Array.from(randomBytes(n), (b) => CROCKFORD[b & 31]).join("");
const CLAVE = "Clave-de-prueba-123";

describe("IP de la VPN del panel", () => {
  const admin = localAdmin();
  const sufijo = randomUUID().slice(0, 8);
  const usuarios: string[] = [];
  let tenantId: string;
  let installationId: string;
  let panelId: string;
  let codigo: string;
  let token: string;
  let clienteAdmin: SupabaseClient;
  let clienteTecnico: SupabaseClient;

  function peticion(vpn?: string): Request {
    const headers: Record<string, string> = { authorization: `Device ${codigo}.${token}` };
    if (vpn !== undefined) headers["x-acc-vpn-ip"] = vpn;
    return new Request("http://localhost/api/device/v1/link-state", { headers });
  }

  async function vpnIp(): Promise<string | null> {
    const { data, error } = await admin.from("panels").select("vpn_ip").eq("id", panelId).single<{ vpn_ip: string | null }>();
    if (error) throw error;
    return data.vpn_ip;
  }

  beforeAll(async () => {
    requireLocalSupabase();
    const t = await admin.from("tenants").insert({ name: `T-vpn-${sufijo}` }).select("id").single();
    if (t.error) throw t.error;
    tenantId = t.data.id;
    const i = await admin.from("installations").insert({ tenant_id: tenantId, name: `I-vpn-${sufijo}` }).select("id").single();
    if (i.error) throw i.error;
    installationId = i.data.id;
    codigo = `PNL-${base32(4)}-${base32(4)}`;
    token = randomBytes(32).toString("base64url");
    const p = await admin
      .from("panels")
      .insert({
        panel_code: codigo,
        panel_secret_hash: sha256(randomBytes(32).toString("hex")),
        device_token_hash: sha256(token),
        installation_id: installationId,
        status: "active",
      })
      .select("id")
      .single<{ id: string }>();
    if (p.error) throw p.error;
    panelId = p.data.id;
    for (const [nombre, rol] of [["admin", "admin"], ["tecnico", "tecnico"]] as const) {
      const id = await createLocalUser(admin, `vpn-${nombre}-${sufijo}@test.local`, CLAVE);
      usuarios.push(id);
      const m = await admin.from("tenant_members").insert({ tenant_id: tenantId, user_id: id, role: rol });
      if (m.error) throw m.error;
    }
    clienteAdmin = await signInLocal(`vpn-admin-${sufijo}@test.local`, CLAVE);
    clienteTecnico = await signInLocal(`vpn-tecnico-${sufijo}@test.local`, CLAVE);
  });

  afterAll(async () => {
    if (!admin) return;
    if (panelId) await admin.from("panels").delete().eq("id", panelId);
    if (tenantId) await admin.from("tenants").delete().eq("id", tenantId);
    for (const u of usuarios) await admin.auth.admin.deleteUser(u);
  });

  it("guarda la IP de la cabecera, la limpia con '-' y la conserva sin cabecera", async () => {
    expect((await linkState(peticion("10.66.0.10"))).status).toBe(200);
    expect(await vpnIp()).toBe("10.66.0.10");

    expect((await linkState(peticion())).status).toBe(200);
    expect(await vpnIp()).toBe("10.66.0.10");

    expect((await linkState(peticion("-"))).status).toBe(200);
    expect(await vpnIp()).toBeNull();
  });

  it("una cabecera vacía limpia la IP; solo la ausencia la conserva", async () => {
    expect(vpnIpFrom(new Request("http://localhost/", { headers: { "x-acc-vpn-ip": "" } }))).toBeNull();
    expect(vpnIpFrom(new Request("http://localhost/"))).toBeUndefined();
    await linkState(peticion("10.66.0.13"));
    expect((await linkState(peticion(""))).status).toBe(200);
    expect(await vpnIp()).toBeNull();
  });

  it("ignora valores inválidos o maliciosos y responde 200", async () => {
    await linkState(peticion("10.66.0.11"));
    for (const malo of ["999.1.1.1", "abc", "10.66.0.1; drop table panels", "fe80::1", "10.66.0.1/24"]) {
      expect((await linkState(peticion(malo))).status).toBe(200);
      expect(await vpnIp()).toBe("10.66.0.11");
    }
  });

  it("listPanelVpnIpsAs: 403 a un técnico y el mapa al admin", async () => {
    await linkState(peticion("10.66.0.12"));
    await expect(listPanelVpnIpsAs(clienteTecnico, tenantId, installationId)).rejects.toMatchObject({ status: 403 });
    await expect(listPanelVpnIpsAs(clienteAdmin, tenantId, installationId)).resolves.toEqual({ [panelId]: "10.66.0.12" });
  });

  it("un técnico no lee panels.vpn_ip por REST", async () => {
    const { error } = await clienteTecnico.from("panels").select("vpn_ip").eq("id", panelId);
    expect(error).not.toBeNull();
  });
});
