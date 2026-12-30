/**
 * Feature flags: se guarda solo lo que cambió. Enviarlas todas pisaría el cambio
 * de otro administrador y dejaría un evento de auditoría por cada flag sin tocar.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen, waitFor } from "@testing-library/react";

const toastMock = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn(), info: vi.fn() }));
vi.mock("@/lib/toast", () => ({ toast: toastMock }));

import { FeatureFlagsCard } from "../_components/administracion/feature-flags-card";
import { escrituras, fallo, montarOps } from "./montar-ops";

const FLAGS = [
  { flag: "busqueda_semantica", enabled: true, rollout_pct: 100, description: "Búsqueda", updated_at: null },
  { flag: "radar_nuevo", enabled: false, rollout_pct: 0, description: "Radar", updated_at: null },
];

const montar = (flags: unknown = FLAGS) =>
  montarOps(<FeatureFlagsCard />, (_url, metodo) => (metodo === "PUT" ? { status: "ok" } : flags));

const guardar = () => screen.getByRole("button", { name: "Guardar cambios" });
const interruptor = (flag: string) => screen.findByRole("switch", { name: `Activar ${flag}` });

afterEach(() => {
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

describe("FeatureFlagsCard", () => {
  it("sin cambios no hay nada que guardar, y volver al valor original deja de contar como cambio", async () => {
    montar();
    const radar = await interruptor("radar_nuevo");
    expect(screen.getByText("busqueda_semantica")).toBeInTheDocument();
    expect(guardar()).toBeDisabled();
    expect(screen.queryByText(/sin guardar/)).not.toBeInTheDocument();

    fireEvent.click(radar);
    expect(guardar()).toBeEnabled();
    fireEvent.click(radar);
    expect(guardar()).toBeDisabled();
  });

  it("guarda solo la flag que cambió y lo confirma", async () => {
    const fetchMock = montar();

    fireEvent.click(await interruptor("radar_nuevo"));
    expect(screen.getByText("1 cambio sin guardar")).toBeInTheDocument();
    fireEvent.click(guardar());

    await waitFor(() => expect(toastMock.success).toHaveBeenCalledWith("Cambios guardados"));
    expect(escrituras(fetchMock)).toEqual([
      // Al encenderla sin tocar el despliegue, va entera: una flag activa al
      // 0 % no enciende nada.
      ["PUT", "/api/v1/feature-flags", { flags: [{ flag: "radar_nuevo", enabled: true, rollout_pct: 100 }] }],
    ]);
  });

  it("descartar devuelve las flags a lo que dice el servidor", async () => {
    const fetchMock = montar();

    fireEvent.click(await interruptor("busqueda_semantica"));
    fireEvent.click(screen.getByRole("button", { name: "Descartar" }));

    expect(await interruptor("busqueda_semantica")).toBeChecked();
    expect(guardar()).toBeDisabled();
    expect(escrituras(fetchMock)).toEqual([]);
  });

  it("con la lectura caída dice que falló, no que no hay flags", async () => {
    montar(fallo());

    expect(await screen.findByText("No se pudieron cargar los feature flags")).toBeInTheDocument();
    expect(screen.queryByText("No hay feature flags definidos")).not.toBeInTheDocument();
  });

  it("sin flags lo dice y no ofrece guardar", async () => {
    montar([]);

    expect(await screen.findByText("No hay feature flags definidos")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Guardar cambios" })).not.toBeInTheDocument();
  });
});
