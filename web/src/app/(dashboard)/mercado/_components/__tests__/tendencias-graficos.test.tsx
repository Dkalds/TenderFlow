/** Los gráficos y las cifras de Tendencias y de Tendencias CPV, con Recharts de verdad. */
import * as React from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));
// jsdom no mide: sin un tamaño fijo Recharts no dibuja nada.
vi.mock("recharts", async (importOriginal) => ({
  ...(await importOriginal<typeof import("recharts")>()),
  ResponsiveContainer: ({ children }: { children: React.ReactElement<{ width: number; height: number }> }) =>
    React.cloneElement(children, { width: 600, height: 300 }),
}));

import { irA, router } from "@/test/navegacion-superficial";
import { TendenciasCpvForecast, TendenciasCpvSeries, TendenciasCpvTop } from "../tendencias-cpv-graficos";
import { TendenciasAcumulado, TendenciasHistograma, TendenciasVolumen } from "../tendencias-graficos";
import { TendenciasKpis } from "../tendencias-kpis";

beforeEach(() => {
  router.push.mockClear();
  irA("/mercado?ccaa=Madrid");
});

it("TendenciasKpis explica el guion sin año anterior; mientras carga no lo afirma", () => {
  const sinVariacion = { totalCount: 0, totalImporte: 0, yoyCount: null, yoyImporte: null, mesPico: undefined };
  const { rerender } = render(<TendenciasKpis {...sinVariacion} isLoading={false} />);
  expect(screen.getAllByText("Sin un año anterior comparable")).toHaveLength(2);
  rerender(<TendenciasKpis {...sinVariacion} isLoading />);
  expect(screen.queryByText("Sin un año anterior comparable")).toBeNull();
});

const SERIE = [
  { period: "2026-01", count: 4, importe: 100 },
  { period: "2026-02", count: 9, importe: 300 },
];

describe("TendenciasVolumen", () => {
  it("la barra de un mes abre ese mes entero con el ámbito puesto", () => {
    const { container } = render(<TendenciasVolumen series={SERIE} isLoading={false} />);
    const barras = container.querySelectorAll(".recharts-bar-rectangle");
    expect(barras).toHaveLength(2);

    fireEvent.click(barras[1]);

    expect(router.push).toHaveBeenCalledOnce();
    const destino = new URL(String(router.push.mock.calls[0][0]), "http://x");
    expect(destino.pathname).toBe("/detalle");
    expect(Object.fromEntries(destino.searchParams)).toMatchObject({
      fecha_desde: "2026-02-01",
      fecha_hasta: "2026-02-28",
      ccaa: "Madrid",
    });
  });

  it("un periodo que no es un mes no navega", () => {
    const { container } = render(
      <TendenciasVolumen series={[{ period: "sin fecha", count: 2, importe: 0 }]} isLoading={false} />,
    );
    fireEvent.click(container.querySelector(".recharts-bar-rectangle")!);
    expect(router.push).not.toHaveBeenCalled();
  });

  it("sin licitaciones lo dice; cargando, todavía no", () => {
    const { rerender } = render(<TendenciasVolumen series={[]} isLoading={false} />);
    expect(screen.getByText("Sin licitaciones")).toBeInTheDocument();
    rerender(<TendenciasVolumen series={[]} isLoading />);
    expect(screen.queryByText("Sin licitaciones")).toBeNull();
  });
});

it("TendenciasAcumulado dibuja el área, y sin importes lo dice", () => {
  const { container, rerender } = render(
    <TendenciasAcumulado data={SERIE.map((p) => ({ period: p.period, importe_acumulado: 1 }))} isLoading={false} />,
  );
  expect(container.querySelectorAll(".recharts-area")).toHaveLength(1);
  rerender(<TendenciasAcumulado data={[]} isLoading={false} />);
  expect(screen.getByText("Sin importes")).toBeInTheDocument();
});

it("TendenciasHistograma rotula la escala logarítmica solo cuando se le pide", () => {
  const bins = [
    { bin_label: "< 10 k€", count: 2 },
    { bin_label: "> 1 M€", count: 900 },
  ] as Parameters<typeof TendenciasHistograma>[0]["bins"];
  const { container, rerender } = render(<TendenciasHistograma bins={bins} useLogScale />);
  expect(screen.getByText(/Escala logarítmica/)).toBeInTheDocument();
  expect(container.querySelectorAll(".recharts-bar-rectangle")).toHaveLength(2);
  rerender(<TendenciasHistograma bins={bins} useLogScale={false} />);
  expect(screen.queryByText(/Escala logarítmica/)).toBeNull();
});

const CPVS = [
  { cpv: "72000000", label: "Servicios TI" },
  { cpv: "48000000", label: "Software" },
];

describe("TendenciasCpvSeries", () => {
  const base = {
    allCpvs: CPVS,
    data: [
      { period: "2026-01", "72000000": 100, "48000000": 50 },
      { period: "2026-02", "72000000": 200, "48000000": 80 },
    ],
    showForecast: false,
    onToggleForecast: () => {},
    isLoading: false,
  };

  it("dibuja solo los CPV elegidos, y cada uno conserva su color aunque se quite el de delante", () => {
    const { container, rerender } = render(
      <TendenciasCpvSeries {...base} effectiveCpvs={new Set(["72000000", "48000000"])} />,
    );
    const colores = () =>
      [...container.querySelectorAll(".recharts-line-curve")].map((trazo) => trazo.getAttribute("stroke"));
    expect(container.querySelectorAll(".recharts-line")).toHaveLength(2);
    expect(screen.getByText("2 CPV")).toBeInTheDocument();
    const software = colores().at(-1);
    expect(software).toBeTruthy();

    rerender(<TendenciasCpvSeries {...base} effectiveCpvs={new Set(["48000000"])} />);
    expect(container.querySelectorAll(".recharts-line")).toHaveLength(1);
    expect(colores()).toEqual([software]);
  });

  it("el botón de previsión dice si está puesta y avisa al pulsarlo", () => {
    const onToggleForecast = vi.fn();
    render(
      <TendenciasCpvSeries {...base} effectiveCpvs={new Set()} showForecast onToggleForecast={onToggleForecast} />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Previsión", pressed: true }));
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
    cpv: "72000000",
    cpvRespuesta: "72000000",
    opciones: CPVS.map((c) => ({ ...c, series: [] })),
    onCpvChange: () => {},
    isLoading: false,
  };

  it("rotula el ámbito que declara la respuesta, no el que se pidió", () => {
    const { rerender } = render(<TendenciasCpvForecast {...base} cpvRespuesta={null} />);
    expect(screen.getByText("Todo el mercado")).toBeInTheDocument();
    expect(screen.getByText(/no de un CPV concreto/)).toBeInTheDocument();

    rerender(<TendenciasCpvForecast {...base} />);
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
    render(<TendenciasCpvForecast {...base} onCpvChange={onCpvChange} />);
    const selector = screen.getByRole("combobox", { name: "Prever" });
    fireEvent.change(selector, { target: { value: "" } });
    fireEvent.change(selector, { target: { value: "48000000" } });
    expect(onCpvChange.mock.calls).toEqual([[null], ["48000000"]]);
  });

  it("una serie corta explica qué probar", () => {
    render(<TendenciasCpvForecast {...base} data={[]} />);
    expect(screen.getByText(/demasiado corta para prever/)).toBeInTheDocument();
  });
});

it("TendenciasCpvTop pinta una barra por CPV, y sin ninguno lo dice", () => {
  const top = CPVS.map((c, i) => ({ cpv: c.cpv, count: 3, importe_total: 1000 * (i + 1) }));
  const { container, rerender } = render(<TendenciasCpvTop topCpvs={top} isLoading={false} />);
  expect(container.querySelectorAll(".recharts-bar-rectangle")).toHaveLength(2);
  rerender(<TendenciasCpvTop topCpvs={[]} isLoading={false} />);
  expect(screen.getByText("Ningún CPV")).toBeInTheDocument();
});
