"use client";

import { useEffect, useState } from "react";
import InputForm, { type InputPayload } from "@/components/InputForm";
import { apiFetch } from "@/lib/api";
import type { InputSetting, Output } from "@/lib/types";

const REFRESH_MS = 3000;

function message(err: unknown): string {
  return err instanceof Error ? err.message : "Ocurrió un error inesperado.";
}

export default function InputsPage() {
  const [inputs, setInputs] = useState<InputSetting[]>([]);
  const [outputs, setOutputs] = useState<Output[]>([]);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");

  useEffect(() => {
    apiFetch<Output[]>("/api/outputs").then(setOutputs, (err) => setError(message(err)));
    let active = true;
    const load = () =>
      apiFetch<InputSetting[]>("/api/inputs").then(
        (list) => active && setInputs(list),
        (err) => active && setError(message(err)),
      );
    load();
    const timer = setInterval(load, REFRESH_MS);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, []);

  async function save(id: number, payload: InputPayload) {
    setSaved("");
    try {
      const updated = await apiFetch<InputSetting>(`/api/inputs/${id}`, { method: "PUT", body: JSON.stringify(payload) });
      setInputs((cur) => cur.map((i) => (i.input_id === id ? updated : i)));
      setError("");
      setSaved(`IN${id + 1} guardada.`);
    } catch (err) {
      setError(message(err));
    }
  }

  return (
    <div className="grid gap-6">
      <h1 className="text-2xl font-semibold">Entradas</h1>
      {error !== "" && (
        <p role="alert" className="rounded border border-danger/40 bg-surface px-4 py-3 text-sm font-medium text-danger">
          {error}
        </p>
      )}
      {saved !== "" && (
        <p role="status" className="text-sm font-medium text-signal">
          {saved}
        </p>
      )}
      <div className="grid gap-4 lg:grid-cols-2">
        {inputs.map((i) => (
          <InputForm
            // El formulario conserva lo que escribe la persona; el estado en vivo llega por props.
            key={i.input_id}
            input={i}
            outputs={outputs}
            onSubmit={(p) => save(i.input_id, p)}
          />
        ))}
      </div>
    </div>
  );
}
