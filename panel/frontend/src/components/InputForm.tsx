"use client";

import { useState, type FormEvent } from "react";
import type { InputSetting, Output } from "@/lib/types";

export interface InputPayload {
  mode: "button" | "sensor";
  pulse_ms: number;
  output_id: number | null;
  debounce_ms: number;
}

const STATE_LABEL = { presence: "Presencia", free: "Libre", unknown: "Desconocido" } as const;
const DEFAULT_DEBOUNCE = 50;
const SENSOR_DEBOUNCE = 200;

function outputName(o: Output): string {
  return o.alias !== "" ? o.alias : `S${o.output_id + 1}`;
}

export default function InputForm({ input, outputs, onSubmit }: {
  input: InputSetting;
  outputs: Output[];
  onSubmit: (payload: InputPayload) => void | Promise<void>;
}) {
  const [mode, setMode] = useState(input.mode);
  const [pulse, setPulse] = useState(String(input.pulse_ms));
  const [output, setOutput] = useState(input.output_id === null ? "" : String(input.output_id));
  const [debounce, setDebounce] = useState(String(input.debounce_ms));
  const [error, setError] = useState("");
  const name = `IN${input.input_id + 1}`;

  function changeMode(next: "button" | "sensor") {
    setMode(next);
    if (next === "sensor" && Number(debounce) === DEFAULT_DEBOUNCE) setDebounce(String(SENSOR_DEBOUNCE));
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    const p = Number(pulse);
    const d = Number(debounce);
    if (pulse.trim() === "" || !Number.isInteger(p) || p < 100 || p > 65000) {
      setError("La duración del pulso debe ser un número entero de 100 a 65000 ms.");
      return;
    }
    if (debounce.trim() === "" || !Number.isInteger(d) || d < 20 || d > 2000) {
      setError("El antirrebote debe ser un número entero de 20 a 2000 ms.");
      return;
    }
    if (mode === "sensor" && output === "") {
      setError("Elige la salida que condiciona el sensor.");
      return;
    }
    setError("");
    await onSubmit({ mode, pulse_ms: p, output_id: mode === "sensor" ? Number(output) : null, debounce_ms: d });
  }

  return (
    <form onSubmit={submit} noValidate className="panel grid gap-4" aria-label={name}>
      <div className="flex items-center justify-between">
        <h2 className="text-lg font-semibold">{name}</h2>
        <span className="text-sm font-medium" aria-label={`Estado de ${name}`}>
          {STATE_LABEL[input.state]}
        </span>
      </div>
      {!input.confirmed && (
        <p role="alert" className="text-sm font-medium text-danger">
          El ATmega no confirmó la configuración. Revisa que tenga el firmware nuevo.
        </p>
      )}
      {error !== "" && (
        <p role="alert" className="text-sm font-medium text-danger">
          {error}
        </p>
      )}
      <label className="text-sm font-medium">
        Modo
        <select className="field" value={mode} onChange={(e) => changeMode(e.target.value as "button" | "sensor")}>
          <option value="button">Botón de salida</option>
          <option value="sensor">Sensor de presencia</option>
        </select>
      </label>
      {mode === "sensor" && (
        <label className="text-sm font-medium">
          Salida que condiciona
          <select className="field" value={output} onChange={(e) => setOutput(e.target.value)}>
            <option value="">Elige una salida</option>
            {outputs.map((o) => (
              <option key={o.output_id} value={String(o.output_id)}>
                {outputName(o)}
              </option>
            ))}
          </select>
        </label>
      )}
      <label className="text-sm font-medium">
        Duración del pulso (ms)
        <input className="field" type="number" min={100} max={65000} value={pulse} onChange={(e) => setPulse(e.target.value)} />
      </label>
      <label className="text-sm font-medium">
        Antirrebote (ms)
        <input className="field" type="number" min={20} max={2000} value={debounce} onChange={(e) => setDebounce(e.target.value)} />
      </label>
      <div>
        <button type="submit" className="btn">
          Guardar {name}
        </button>
      </div>
    </form>
  );
}
