import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import InputsPage from "./page";

const outputs = vi.hoisted(() => [
  { output_id: 0, duration_ms: 3000, reader_mask: 3, enabled: true, alias: "Pluma vehicular" },
  { output_id: 1, duration_ms: 3000, reader_mask: 12, enabled: true, alias: "" },
]);
const inputs = vi.hoisted(() => [
  { input_id: 0, mode: "button", pulse_ms: 3000, output_id: null, debounce_ms: 50, state: "unknown", confirmed: true },
  { input_id: 1, mode: "sensor", pulse_ms: 3000, output_id: 1, debounce_ms: 200, state: "presence", confirmed: true },
]);
const apiFetch = vi.hoisted(() => vi.fn());
vi.mock("@/lib/api", () => ({ apiFetch }));

function serve(list: unknown[]) {
  apiFetch.mockImplementation((path: string) => Promise.resolve(path === "/api/outputs" ? outputs : list));
}

describe("InputsPage", () => {
  beforeEach(() => {
    apiFetch.mockReset();
    serve(inputs);
  });

  it("en modo botón no muestra estado de sensor, sino qué hace la entrada", async () => {
    render(<InputsPage />);
    const form = await screen.findByRole("form", { name: "IN1" });
    expect(within(form).queryByLabelText("Estado de IN1")).not.toBeInTheDocument();
    expect(within(form).getByText("Abre S1 al presionarse, durante 3 s.")).toBeInTheDocument();
  });

  it("en modo sensor muestra el piloto con la salida que condiciona", async () => {
    render(<InputsPage />);
    const estado = await screen.findByLabelText("Estado de IN2");
    expect(estado).toHaveTextContent("Presencia");
    expect(estado).toHaveTextContent("S2 puede abrir");
  });

  it("sin señal del sensor lo dice y avisa que no abre", async () => {
    serve([inputs[0], { ...inputs[1], state: "unknown" }]);
    render(<InputsPage />);
    const estado = await screen.findByLabelText("Estado de IN2");
    expect(estado).toHaveTextContent("Sin señal");
    expect(estado).toHaveTextContent("No llega la señal del sensor; S2 no abre");
  });

  it("al cambiar a sensor sin guardar no muestra un estado viejo", async () => {
    const user = userEvent.setup();
    render(<InputsPage />);
    const form = await screen.findByRole("form", { name: "IN1" });
    await user.selectOptions(within(form).getByLabelText("Modo"), "sensor");
    expect(within(form).queryByLabelText("Estado de IN1")).not.toBeInTheDocument();
    expect(within(form).getByText("Guarda para ver el estado del sensor.")).toBeInTheDocument();
  });

  it("muestra Libre", async () => {
    serve([{ ...inputs[1], state: "free" }]);
    render(<InputsPage />);
    expect(await screen.findByLabelText("Estado de IN2")).toHaveTextContent("Libre");
  });

  it("avisa cuando el ATmega no confirmó la configuración", async () => {
    serve([{ ...inputs[0], confirmed: false }, inputs[1]]);
    render(<InputsPage />);
    const form = await screen.findByRole("form", { name: "IN1" });
    expect(within(form).getByRole("alert")).toHaveTextContent(
      "El ATmega no confirmó la configuración. Revisa que tenga el firmware nuevo.",
    );
    expect(within(screen.getByRole("form", { name: "IN2" })).queryByRole("alert")).not.toBeInTheDocument();
  });

  it("cambiar a sensor muestra la salida (alias o S#) y propone 200 ms", async () => {
    const user = userEvent.setup();
    render(<InputsPage />);
    const form = await screen.findByRole("form", { name: "IN1" });
    expect(within(form).queryByLabelText("Salida que condiciona")).not.toBeInTheDocument();
    await user.selectOptions(within(form).getByLabelText("Modo"), "sensor");
    const select = within(form).getByLabelText("Salida que condiciona");
    expect(within(select).getAllByRole("option").map((o) => o.textContent)).toEqual(["Elige una salida", "Pluma vehicular", "S2"]);
    expect(within(form).getByLabelText("Antirrebote (ms)")).toHaveValue(200);
  });

  it("guarda la configuración del sensor", async () => {
    const user = userEvent.setup();
    render(<InputsPage />);
    const form = await screen.findByRole("form", { name: "IN1" });
    await user.selectOptions(within(form).getByLabelText("Modo"), "sensor");
    await user.click(within(form).getByRole("button", { name: "Guardar IN1" }));
    expect(within(form).getByText("Elige la salida que condiciona el sensor.")).toBeInTheDocument();
    await user.selectOptions(within(form).getByLabelText("Salida que condiciona"), "0");
    apiFetch.mockResolvedValueOnce({ ...inputs[0], mode: "sensor", output_id: 0, debounce_ms: 200 });
    await user.click(within(form).getByRole("button", { name: "Guardar IN1" }));
    expect(apiFetch).toHaveBeenLastCalledWith("/api/inputs/0", {
      method: "PUT",
      body: JSON.stringify({ mode: "sensor", pulse_ms: 3000, output_id: 0, debounce_ms: 200 }),
    });
    expect(await screen.findByRole("status")).toHaveTextContent("IN1 guardada.");
  });
});
