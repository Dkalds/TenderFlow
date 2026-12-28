/**
 * Los tres gráficos de Tendencias CPV, con Recharts de verdad: qué series se
 * dibujan, con qué ámbito se rotula la previsión y qué se dice sin datos.
 */
import * as React from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

// jsdom no mide: sin un tamaño fijo Recharts no dibuja nada.
vi.mock("recharts", async (importOriginal) => ({
  ...(await importOriginal<typeof import("recharts")>()),
  ResponsiveContainer: ({ children }: { children: React.ReactElement<{ width: number; height: number }> }) =>
    React.cloneElement(children, { width: 600, height: 300 }),
}));

import { TendenciasCpvForecast, TendenciasCpvSeries, TendenciasCpvTop } from "../tendencias-cpv-graficos";

const CPVS = [
  { cpv: "72000000", label: "Servicios TI" },
  { cpv: "48000000", label: "Software" },
];
const SERIE = [
  { period: "2026-01", "72000000": 100, "48000000": 50 },
  { period: "2026-02", "72000000": 200, "48000000": 80 },
];

describe("TendenciasCpvSeries", () => {
  const base = { allCpvs: CPVS, data: SERIE, showForecast: false, onToggleForecast: () => {}, isLoading: false };

  it("dibuja solo los CPV elegidos", () => {
    const { container, rerender } = render(
      <TendenciasCpvSeries {...base} effectiveCpvs={new Set(["72000000", "48000000"])} />,
    );
    expect(container.querySelectorAll(".recharts-line")).toHaveLength(2);
    expect(screen.getByText("2 CPV")).toBeInTheDocument();

    rerender(<TendenciasCpvSeries {...base} effectiveCpvs={new Set(["48000000"])} />);
    expect(container.querySelectorAll(".recharts-line")).toHaveLength(1);
  });

  it("un CPV conserva su color aunque se quite el de delante", () => {
    const color = (elegidos: string[]) => {
      const { container, unmount } = render(<TendenciasCpvSeries {...base} effectiveCpvs={new Set(elegidos)} />);
      const trazos = [...container.querySelectorAll(".recharts-line-curve")].map((t) => t.getAttribute("stroke"));
      unmount();
      return trazos.at(-1);
    };
    expect(color(["48000000"])).toBeTruthy();
    expect(color(["48000000"])).toBe(color(["72000000", "48000000"]));
  });

  it("el botón de previsión dice si está puesta y avisa al pulsarlo", () => {
    const onToggleForecast = vi.fn();
    render(
      <TendenciasCpvSeries {...base} effectiveCpvs={new Set()} showForecast onToggleForecast={onToggleForecast} />,
    );
    const boton = screen.getByRole("button", { name: "Previsión", pressed: true });
    fireEvent.click(boton);
    expect(onToggleForecast).toHaveBeenCalledOnce();
  });

  it("sin datos dice que no hay serie; cargando, todavía no", () => {
    const { rerender } = render(<TendenciasCpvSeries {...base} data={[]} effectiveCpvs={new Set()} />);
    expect(screen.getByText("Sin serie")).toBeInTheDocument();
    rerender(<TendenciasCpvSeries {...base} data={[]} effectiveCpvs={new Set()} isLoading />);
    expect(screen.queryByText("Sin serie")).toBeNull();
  });
});

describe("TendenciasCpvForecast", () => {
  const base = {
    data: [
      { mes: "2026-01", historico: 10 },
      { mes: "2026-02", historico: 12 },
      { mes: "2026-03", forecast_val: 13, lower: 9, upper: 17 },
      { mes: "2026-04", forecast_val: 14, lower: 8, upper: 20 },
    ],
    opciones: CPVS.map((c) => ({ ...c, series: [] })),
    onCpvChange: () => {},
    isLoading: false,
  };

  it("rotula el ámbito que declara la respuesta, no el que se pidió", () => {
    render(<TendenciasCpvForecast {...base} cpv="72000000" cpvRespuesta={null} />);
    expect(screen.getByText("Todo el mercado")).toBeInTheDocument();
    expect(screen.getByText(/no de un CPV concreto/)).toBeInTheDocument();
  });

  it("de un CPV, lo nombra", () => {
    render(<TendenciasCpvForecast {...base} cpv="72000000" cpvRespuesta="72000000" />);
    expect(screen.getByText("CPV 72000000")).toBeInTheDocument();
    expect(screen.getByText("Servicios TI")).toBeInTheDocument();
  });

  it("dibuja la banda, el histórico y la previsión, cada uno con su trazado", () => {
    const { container } = render(<TendenciasCpvForecast {...base} cpv={null} cpvRespuesta={null} />);
    // Recharts pinta el grupo aunque la serie no tenga datos: lo que falta entonces es la `d`.
    const trazados = [...container.querySelectorAll(".recharts-area-area, .recharts-line-curve")];
    expect(trazados).toHaveLength(4);
    for (const trazado of trazados) expect(trazado.getAttribute("d")).toBeTruthy();
  });

  it("elegir «Mercado entero» manda null y un CPV, su código", () => {
    const onCpvChange = vi.fn();
    render(<TendenciasCpvForecast {...base} cpv="72000000" cpvRespuesta="72000000" onCpvChange={onCpvChange} />);
    const selector = screen.getByRole("combobox", { name: "Prever" });
    fireEvent.change(selector, { target: { value: "" } });
    fireEvent.change(selector, { target: { value: "48000000" } });
    expect(onCpvChange.mock.calls).toEqual([[null], ["48000000"]]);
  });

  it("una serie corta explica qué probar", () => {
    render(<TendenciasCpvForecast {...base} data={[]} cpv="72000000" cpvRespuesta="72000000" />);
    expect(screen.getByText(/demasiado corta para prever/)).toBeInTheDocument();
  });
});

describe("TendenciasCpvTop", () => {
  it("pinta una barra por CPV, y sin ninguno lo dice", () => {
    const top = CPVS.map((c, i) => ({ cpv: c.cpv, count: 3, importe_total: 1000 * (i + 1) }));
    const { container, rerender } = render(<TendenciasCpvTop topCpvs={top} isLoading={false} />);
    expect(container.querySelectorAll(".recharts-bar-rectangle")).toHaveLength(2);
    rerender(<TendenciasCpvTop topCpvs={[]} isLoading={false} />);
    expect(screen.getByText("Ningún CPV")).toBeInTheDocument();
  });
});
