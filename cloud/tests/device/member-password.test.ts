import { randomUUID } from "node:crypto";
import type { SupabaseClient } from "@supabase/supabase-js";
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest";
import { HttpError } from "@/lib/errors";
import {
  CAMBIO_PROPIO,
  NO_ES_MIEMBRO,
  OTRA_ORGANIZACION,
  listTenantMembersAsPlatformAdmin,
  setMemberPasswordAs,
  setUserPasswordAsPlatformAdmin,
} from "@/lib/tenants/members";
import { createLocalUser, localAdmin, requireLocalSupabase, signInLocal } from "../helpers/supabase-local";

/** Cambio de contraseña sin correo (admin del tenant y súper admin) contra el Supabase local. */
const CLAVE = "Clave-de-prueba-123";
const NUEVA = "Clave-nueva-456";

async function fallo(promesa: Promise<unknown>): Promise<{ status: number; message: string }> {
  try {
    await promesa;
  } catch (error) {
    if (error instanceof HttpError) return { status: error.status, message: error.message };
    throw error;
  }
  throw new Error("Se esperaba un HttpError y la operación salió bien.");
}

describe("cambiar contraseña de un usuario sin correo", () => {
  const admin = localAdmin();
  const sufijo = randomUUID().slice(0, 8);
  const correo = (n: string) => `pw-${n}-${sufijo}@test.local`.toLowerCase();
  const nombres = ["super", "adminA", "tecnicoA", "excl", "excl2", "compartido", "otroSuper", "ajeno"] as const;
  let ids: Record<(typeof nombres)[number], string>;
  let tenantA: string;
  let tenantB: string;
  let superAdmin: SupabaseClient;
  let adminA: SupabaseClient;
  let tecnicoA: SupabaseClient;

  async function nuevoTenant(nombre: string): Promise<string> {
    const { data, error } = await admin.from("tenants").insert({ name: `${nombre} ${sufijo}` }).select("id").single<{ id: string }>();
    if (error) throw error;
    return data.id;
  }

  beforeAll(async () => {
    requireLocalSupabase();
    const creados = await Promise.all(nombres.map((n) => createLocalUser(admin, correo(n), CLAVE)));
    ids = Object.fromEntries(nombres.map((n, i) => [n, creados[i]])) as typeof ids;
    for (const id of [ids.super, ids.otroSuper]) {
      const { error } = await admin.from("platform_admins").insert({ user_id: id });
      if (error) throw error;
    }
    tenantA = await nuevoTenant("PW A");
    tenantB = await nuevoTenant("PW B");
    const { error } = await admin.from("tenant_members").insert([
      { tenant_id: tenantA, user_id: ids.adminA, role: "admin" },
      { tenant_id: tenantA, user_id: ids.tecnicoA, role: "tecnico" },
      { tenant_id: tenantA, user_id: ids.excl, role: "tecnico" },
      { tenant_id: tenantA, user_id: ids.excl2, role: "tecnico" },
      { tenant_id: tenantA, user_id: ids.compartido, role: "tecnico" },
      { tenant_id: tenantB, user_id: ids.compartido, role: "admin" },
      { tenant_id: tenantA, user_id: ids.otroSuper, role: "tecnico" },
      { tenant_id: tenantB, user_id: ids.ajeno, role: "admin" },
    ]);
    if (error) throw error;
    [superAdmin, adminA, tecnicoA] = await Promise.all(
      (["super", "adminA", "tecnicoA"] as const).map((n) => signInLocal(correo(n), CLAVE)),
    );
  });

  afterAll(async () => {
    vi.unstubAllEnvs();
    await admin.from("tenants").delete().in("id", [tenantA, tenantB]);
    await admin.from("platform_admins").delete().in("user_id", [ids.super, ids.otroSuper]);
    for (const id of Object.values(ids)) await admin.auth.admin.deleteUser(id);
  });

  it("el admin del tenant cambia la contraseña de un miembro exclusivo y la anterior deja de valer", async () => {
    await signInLocal(correo("excl"), CLAVE); // abre una sesión
    await setMemberPasswordAs(adminA, tenantA, ids.excl, NUEVA);
    await expect(signInLocal(correo("excl"), NUEVA)).resolves.toBeDefined();
    await expect(signInLocal(correo("excl"), CLAVE)).rejects.toThrow();
  });

  it("cierra las sesiones del usuario", async () => {
    await signInLocal(correo("excl2"), CLAVE);
    const antes = await contarSesiones(ids.excl2);
    expect(antes).toBeGreaterThan(0);
    await setMemberPasswordAs(adminA, tenantA, ids.excl2, NUEVA);
    expect(await contarSesiones(ids.excl2)).toBe(0);
  });

  it("un técnico recibe 403", async () => {
    expect((await fallo(setMemberPasswordAs(tecnicoA, tenantA, ids.excl, NUEVA))).status).toBe(403);
  });

  it("un usuario que no es miembro, o un id que no es uuid, da 404", async () => {
    expect(await fallo(setMemberPasswordAs(adminA, tenantA, ids.ajeno, NUEVA))).toEqual({ status: 404, message: NO_ES_MIEMBRO });
    expect(await fallo(setMemberPasswordAs(adminA, tenantA, "no-es-uuid", NUEVA))).toEqual({ status: 404, message: NO_ES_MIEMBRO });
    expect(await fallo(setMemberPasswordAs(adminA, tenantA, randomUUID(), NUEVA))).toEqual({ status: 404, message: NO_ES_MIEMBRO });
  });

  it("un miembro de otro tenant también o súper admin da 403 y su contraseña no cambia", async () => {
    expect(await fallo(setMemberPasswordAs(adminA, tenantA, ids.compartido, NUEVA))).toEqual({ status: 403, message: OTRA_ORGANIZACION });
    expect(await fallo(setMemberPasswordAs(adminA, tenantA, ids.otroSuper, NUEVA))).toEqual({ status: 403, message: OTRA_ORGANIZACION });
    await expect(signInLocal(correo("compartido"), CLAVE)).resolves.toBeDefined();
    await expect(signInLocal(correo("otroSuper"), CLAVE)).resolves.toBeDefined();
  });

  it("con el propio userId responde 400", async () => {
    expect(await fallo(setMemberPasswordAs(adminA, tenantA, ids.adminA, NUEVA))).toEqual({ status: 400, message: CAMBIO_PROPIO });
  });

  it("una contraseña de 3 caracteres responde 400 y no cambia nada", async () => {
    expect((await fallo(setMemberPasswordAs(adminA, tenantA, ids.tecnicoA, "abc"))).status).toBe(400);
    await expect(signInLocal(correo("tecnicoA"), CLAVE)).resolves.toBeDefined();
  });

  it("el súper admin cambia la contraseña de un usuario de dos tenants", async () => {
    await setUserPasswordAsPlatformAdmin(superAdmin, tenantA, ids.compartido, NUEVA);
    await expect(signInLocal(correo("compartido"), NUEVA)).resolves.toBeDefined();
    await expect(signInLocal(correo("compartido"), CLAVE)).rejects.toThrow();
  });

  it("quien no es súper admin recibe 403 en las funciones de súper admin", async () => {
    expect((await fallo(setUserPasswordAsPlatformAdmin(adminA, tenantA, ids.excl, NUEVA))).status).toBe(403);
    expect((await fallo(listTenantMembersAsPlatformAdmin(adminA, tenantA))).status).toBe(403);
  });

  it("el súper admin lista correos y roles del tenant", async () => {
    const lista = await listTenantMembersAsPlatformAdmin(superAdmin, tenantA);
    const adminAFila = lista.find((m) => m.userId === ids.adminA);
    expect(adminAFila).toEqual({ userId: ids.adminA, email: correo("adminA"), role: "admin" });
    expect(lista.find((m) => m.userId === ids.tecnicoA)?.role).toBe("tecnico");
    expect(lista.some((m) => m.userId === ids.ajeno)).toBe(false);
  });

  async function contarSesiones(userId: string): Promise<number> {
    const { count, error } = await sesionesDirectas(userId);
    if (error) throw error;
    return count;
  }

  async function sesionesDirectas(userId: string): Promise<{ count: number; error: Error | null }> {
    const url = process.env.SUPABASE_DB_URL ?? "postgresql://postgres:postgres@127.0.0.1:54322/postgres";
    const { execFileSync } = await import("node:child_process");
    try {
      const out = execFileSync("psql", [url, "-Atc", `select count(*) from auth.sessions where user_id = '${userId}'`]).toString();
      return { count: Number(out.trim()), error: null };
    } catch (e) {
      return { count: 0, error: e as Error };
    }
  }
});
