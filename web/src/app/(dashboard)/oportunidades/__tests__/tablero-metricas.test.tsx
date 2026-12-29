import { afterEach, describe, expect, it } from "vitest";
import { cleanup, render, screen, within } from "@testing-library/react";
import type { PursuitMetrics } from "@/hooks/use-pursuits";
import { TableroMetricas } from "../_components/tablero-metricas";
import { importesPorFase } from "../_lib/fases";

const METRICAS = {
  organization_id: 7,
  pipeline_value_eur: 500_000,
  pipeline_sin_importe: 1,
  prevision_trimestral: { "2026-Q4": 340_000, "2027-Q2": 90_000 },
  pursuits_won: 2,
  pursuits_lost: 3,
  pursuits_desiertas: 1,
  awarded_amount_eur: 120_000,
  oportunidades_por_estado: [
    { estado: "identified", n: 3, importe_eur: 400_000, sin_importe: 1 },
    { estado: "qualifying", n: 0, importe_eur: 0, sin_importe: 0 },
    { estado: "preparing", n: 1, importe_eur: 100_000, sin_importe: 0 },
    { estado: "won", n: 2, importe_eur: 900_000, sin_importe: 0 },
  ],
} as unknown as PursuitMetrics;

function prevision() {
  return within(screen.getByText("Previsión del trimestre").closest<HTMLElement>("[data-slot=cifra]")!);
}

afterEach(cleanup);

describe("TableroMetricas", () => {
  it("la previsión es la del trimestre en curso, no la del más lejano", () => {
    render(<TableroMetricas metrics={METRICAS} cargando={false} ahora={new Date(2026, 11, 21)} />);
    expect(prevision().getByText("T4 2026, ponderada por fase")).toBeInTheDocument();
    expect(prevision().getByText(/^340/)).toBeInTheDocument();
  });

  it("sin nada en el trimestre en curso no enseña otro como si lo fuera: dice cuándo es lo próximo", () => {
    render(<TableroMetricas metrics={METRICAS} cargando={false} ahora={new Date(2027, 1, 1)} />);
    expect(prevision().getByText("—")).toBeInTheDocument();
    expect(prevision().getByText(/^Lo próximo, 90.* en T2 2027$/)).toBeInTheDocument();
  });

  it("si las métricas no cargaron lo dice, en vez de afirmar que no hay nada con fecha", () => {
    render(<TableroMetricas metrics={undefined} cargando={false} />);
    expect(prevision().getByText("No se pudo cargar")).toBeInTheDocument();
  });

  it("el hueco de importe se mide sobre las abiertas, y sin hueco no se menciona", () => {
    const { rerender } = render(<TableroMetricas metrics={METRICAS} cargando={false} />);
    expect(
      screen.getByText("1 de 4 abiertas sin importe comparable, fuera del valor y la previsión"),
    ).toBeInTheDocument();

    rerender(<TableroMetricas metrics={{ ...METRICAS, pipeline_sin_importe: 0 }} cargando={false} />);
    expect(screen.queryByText(/sin importe comparable/)).not.toBeInTheDocument();
  });

  it("una desierta no cuenta como perdida", () => {
    render(<TableroMetricas metrics={METRICAS} cargando={false} />);
    expect(screen.getByText("2 ganadas y 2 perdidas, histórico")).toBeInTheDocument();
  });
});

describe("importesPorFase", () => {
  it("mide cada fase abierta contra la mayor y deja fuera vacías y cerradas", () => {
    const importes = importesPorFase(METRICAS.oportunidades_por_estado!);
    expect([...importes.keys()]).toEqual(["identified", "preparing"]);
    expect(importes.get("identified")).toEqual({ valor: 400_000, pct: 100, sinImporte: 1 });
    expect(importes.get("preparing")?.pct).toBe(25);
  });
});
