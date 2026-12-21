"use client";

import { useState, useTransition, type FormEvent } from "react";
import type { Notice } from "@/components/Notices";
import PasswordFields, { passwordMismatch } from "@/components/PasswordFields";
import type { ActionResult } from "@/lib/actions";
import type { TenantMember } from "@/lib/tenants/members";

/**
 * Formulario en línea para poner una contraseña nueva a un miembro, sin correo. La contraseña no se
 * conserva tras enviar. Si la acción falla, se muestra el error recibido tal cual.
 */
export default function ChangePasswordForm({
  member,
  onSubmit,
  onNotice,
  onClose,
}: {
  member: TenantMember;
  onSubmit: (userId: string, password: string, confirm: string) => Promise<ActionResult>;
  onNotice: (notice: Notice) => void;
  onClose: () => void;
}) {
  const [clave, setClave] = useState("");
  const [repetida, setRepetida] = useState("");
  const [pendiente, startTransition] = useTransition();

  function enviar(e: FormEvent) {
    e.preventDefault();
    const distintas = passwordMismatch(clave, repetida);
    if (distintas) {
      onNotice({ kind: "error", text: distintas });
      return;
    }
    onNotice(null);
    startTransition(async () => {
      const r = await onSubmit(member.userId, clave, repetida);
      if (!r.ok) {
        onNotice({ kind: "error", text: r.error });
        return;
      }
      onNotice({ kind: "ok", text: `Contraseña actualizada. Se cerraron las sesiones de ${member.email}.` });
      onClose();
    });
  }

  return (
    <form onSubmit={enviar} noValidate className="panel" aria-labelledby="cambiar-contrasena">
      <h2 id="cambiar-contrasena" className="text-lg font-semibold [overflow-wrap:anywhere]">
        Cambiar contraseña de {member.email}
      </h2>
      <p className="mt-1 text-sm text-muted">
        Se pone la contraseña nueva sin enviar ningún correo y se cierran todas sus sesiones abiertas.
      </p>
      <div className="mt-4 grid gap-4 sm:grid-cols-2 sm:items-end">
        <PasswordFields
          label="Nueva contraseña"
          confirmationLabel="Repite la nueva contraseña"
          password={clave}
          confirmation={repetida}
          onPassword={setClave}
          onConfirmation={setRepetida}
        />
        <div className="flex gap-3 sm:col-span-2">
          <button type="submit" className="btn" disabled={pendiente}>
            {pendiente ? "Guardando…" : "Guardar contraseña"}
          </button>
          <button type="button" className="btn-quiet" onClick={onClose}>
            Cancelar
          </button>
        </div>
      </div>
    </form>
  );
}
