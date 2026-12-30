import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { PrediccionBajaBlock } from "@/components/prediccion-baja";
import { TooltipProvider } from "@/components/ui/tooltip";

function renderWithData(id: string, data: unknown) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  if (data !== undefined) qc.setQueryData(["prediccion-baja", id], data);
  return render(
    <QueryClientProvider client={qc}>
      {/* F1.8: la cabecera lleva el `?` del glosario, que es un Tooltip. */}
      <TooltipProvider>
        <PrediccionBajaBlock licitacionId={id} />
      </TooltipProvider>
    </QueryClientProvider>,
  );
}

describe("PrediccionBajaBlock", () => {
  it("renders nothing when there is no prediction", () => {
    const { container } = renderWithData("L0", undefined);
    expect(container.firstChild).toBeNull();
  });

  it("renders the model interval with the model badge", () => {
    renderWithData("L1", {
      licitacion_id: "L1",
      p10: 0.05,
      p50: 0.15,
      p90: 0.3,
      model_version: 3,
      computed_at: "2025-01-15T10:00:00Z",
      serving: "modelo",
    });
    expect(screen.getByText("Baja esperada")).toBeInTheDocument();
    expect(screen.getByText("Modelo v3")).toBeInTheDocument();
    // Median formatted as a percentage.
    expect(screen.getByText("15,0%")).toBeInTheDocument();
    expect(screen.getByText("· intervalo 80%: 5,0% – 30,0%")).toBeInTheDocument();
  });

  it("shows the probability of an award without discount when the model gives it", () => {
    renderWithData("L6", {
      licitacion_id: "L6",
      p10: 0,
      p50: 0.1,
      p90: 0.25,
      model_version: "4",
      computed_at: "2026-11-07T03:00:00Z",
      serving: "modelo",
      prob_sin_baja: 0.35,
    });
    expect(screen.getByText("Adjudicar sin baja")).toBeInTheDocument();
    expect(screen.getByText("35,0%")).toBeInTheDocument();
  });

  it("omits the award-without-discount line when the response does not carry it", () => {
    renderWithData("L7", {
      licitacion_id: "L7",
      p10: 0.1,
      p50: 0.2,
      p90: 0.4,
      model_version: null,
      computed_at: "2026-11-07T03:00:00Z",
      serving: "baseline",
    });
    expect(screen.queryByText("Adjudicar sin baja")).not.toBeInTheDocument();
  });

  it("renders the baseline label when serving is baseline", () => {
    renderWithData("L2", {
      licitacion_id: "L2",
      p10: 0.1,
      p50: 0.2,
      p90: 0.4,
      model_version: null,
      computed_at: "2025-02-01T10:00:00Z",
      serving: "baseline",
    });
    expect(screen.getByText("Estimación histórica")).toBeInTheDocument();
  });

  it("compares estimated vs real baja for an awarded tender with prior estimate", () => {
    renderWithData("L3", {
      licitacion_id: "L3",
      p10: 0.05,
      p50: 0.12,
      p90: 0.2,
      model_version: 3,
      computed_at: "2025-01-15T10:00:00Z",
      serving: "modelo",
      baja_real: 0.18,
      importe_adjudicado: 82000,
    });
    expect(screen.getByText("Baja estimada vs. real")).toBeInTheDocument();
    expect(screen.getByText("12,0%")).toBeInTheDocument();
    expect(screen.getByText("18,0%")).toBeInTheDocument();
    expect(screen.getByText("+6,0% vs. estimado")).toBeInTheDocument();
  });

  it("shows the per-lot breakdown next to the aggregate when lots were scored", () => {
    renderWithData("L5", {
      licitacion_id: "L5",
      p10: 0.05,
      p50: 0.15,
      p90: 0.3,
      model_version: "3",
      computed_at: "2026-09-18T03:00:00Z",
      serving: "modelo",
      lotes: [
        {
          lote_id: 11,
          lote_numero: "1",
          p10: 0.2,
          p50: 0.28,
          p90: 0.35,
          model_version: null,
          computed_at: "2026-09-18T03:00:00Z",
          serving: "baseline",
        },
      ],
    });
    // La cifra del expediente sigue siendo la principal.
    expect(screen.getByText("15,0%")).toBeInTheDocument();
    expect(screen.getByText("Por lote")).toBeInTheDocument();
    expect(screen.getByText("Lote 1")).toBeInTheDocument();
    expect(screen.getByText("28,0%")).toBeInTheDocument();
    expect(screen.getByText("· 20,0% – 35,0%")).toBeInTheDocument();
  });

  it("omits the per-lot block when no lot has its own estimate", () => {
    renderWithData("L6", {
      licitacion_id: "L6",
      p10: 0.05,
      p50: 0.15,
      p90: 0.3,
      model_version: null,
      computed_at: "2026-09-18T03:00:00Z",
      serving: "baseline",
    });
    expect(screen.queryByText("Por lote")).not.toBeInTheDocument();
  });

  it("renders only the real baja for an awarded tender with no prior estimate", () => {
    renderWithData("L4", { licitacion_id: "L4", baja_real: 0.2, importe_adjudicado: 40000 });
    expect(screen.getByText("Baja real")).toBeInTheDocument();
    expect(screen.getByText("20,0%")).toBeInTheDocument();
    expect(screen.getByText("Sin estimación del modelo previa a la adjudicación.")).toBeInTheDocument();
  });
});
