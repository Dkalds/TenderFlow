/**
 * La serie mensual de Tendencias: la barra de un mes abre lo publicado ese mes
 * sin perder el ámbito, y cada tramo de importe lleva escrita su cifra.
 */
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
import { TendenciasAcumulado, TendenciasHistograma, TendenciasVolumen } from "../tendencias-graficos";

const SERIE = [
  { period: "2026-01", count: 4, importe: 100 },
  { period: "2026-02", count: 9, importe: 300 },
];

beforeEach(() => {
  router.push.mockClear();
  irA("/mercado?ccaa=Madrid");
});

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

describe("TendenciasAcumulado", () => {
  it("dibuja el área, y sin importes lo dice", () => {
    const { container, rerender } = render(
      <TendenciasAcumulado data={SERIE.map((p) => ({ period: p.period, importe_acumulado: 1 }))} isLoading={false} />,
    );
    expect(container.querySelectorAll(".recharts-area")).toHaveLength(1);
    rerender(<TendenciasAcumulado data={[]} isLoading={false} />);
    expect(screen.getByText("Sin importes")).toBeInTheDocument();
  });
});

describe("TendenciasHistograma", () => {
  const BINS = [
    { bin_label: "< 10 k€", count: 2 },
    { bin_label: "> 1 M€", count: 900 },
  ] as Parameters<typeof TendenciasHistograma>[0]["bins"];

  it("un tramo a cero no pinta barra pero conserva su rótulo, y la escala no es logarítmica", () => {
    const { container } = render(
      <TendenciasHistograma bins={[{ ...BINS[0], bin_label: "sin ninguna", count: 0 }, ...BINS]} />,
    );
    expect(container.querySelectorAll(".recharts-bar-rectangle")).toHaveLength(2);
    expect(screen.getByText("sin ninguna")).toBeInTheDocument();
    expect(screen.queryByText(/Escala logarítmica/)).toBeNull();
  });
});
