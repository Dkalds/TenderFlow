import { describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import { SourceFreshnessPanel } from "@/components/source-freshness-panel";
import { TooltipProvider } from "@/components/ui/tooltip";

function fuente(source: string, extra: Record<string, unknown> = {}) {
  return {
    source,
    status: "success",
    last_success_at: "2026-07-30T09:00:00Z",
    last_seen_updated: null,
    cursor_updated_at: null,
    lag_hours: 2,
    detected_within_24h_pct: 97.5,
    sample_size: 40,
    fetched: 10,
    parsed: 10,
    discarded: 0,
    errors: 0,
    is_degraded: false,
    is_backfill: false,
    is_disabled: false,
    warning: null,
    ...extra,
  };
}

const respuesta = vi.hoisted(() => ({ data: undefined as unknown }));
vi.mock("@/hooks/use-source-freshness", () => ({
  useSourceFreshness: () => ({ isLoading: false, isFetching: false, error: null, refetch: vi.fn(), ...respuesta }),
}));

function montar(sources: unknown[], healthy: number, total: number) {
  respuesta.data = {
    healthy_sources: healthy,
    total_sources: total,
    healthy_sources_pct: total ? (healthy / total) * 100 : 0,
    generated_at: "2026-07-30T00:00:00Z",
    sources,
  };
  render(<SourceFreshnessPanel />, { wrapper: TooltipProvider });
}

const CUMPLEN = "Todas las fuentes activas cumplen el SLA";
const LOTES = { name: "Cargas históricas por mes" };

describe("SourceFreshnessPanel", () => {
  it("makes a degraded source visible alongside its SLA measurements", () => {
    const caida = fuente("TED", {
      status: "failed",
      last_success_at: null,
      lag_hours: null,
      detected_within_24h_pct: null,
      sample_size: 0,
      errors: 1,
      is_degraded: true,
      warning: "No hay una ingesta exitosa registrada.",
    });
    montar([fuente("PLACSP"), caida], 1, 2);

    for (const texto of [/1 fuente degradada/, "PLACSP", "TED", "97,5%", "Sin ingesta"]) {
      expect(screen.getByText(texto)).toBeInTheDocument();
    }
  });

  it("los lotes de carga histórica van aparte y no cuentan como fuentes", () => {
    montar(
      [
        fuente("placsp"),
        fuente("bulk_202607", { status: "failed", last_success_at: null, lag_hours: null, is_backfill: true }),
        fuente("bulk_202608", {
          status: "running",
          is_backfill: true,
          warning: "La fuente sigue marcada como ejecutándose; el proceso pudo quedar interrumpido.",
        }),
        fuente("bulk_202609", { is_backfill: true }),
      ],
      1,
      1,
    );

    expect(screen.getByText(CUMPLEN)).toBeInTheDocument();
    expect(screen.queryByText(/degradada/)).not.toBeInTheDocument();

    const vivas = screen.getByRole("table", { name: "Frescura, latencia y cobertura por fuente" });
    expect(within(vivas).getByText("placsp")).toBeInTheDocument();
    expect(within(vivas).queryByText("bulk_202607")).not.toBeInTheDocument();

    const lotes = within(screen.getByRole("table", LOTES));
    expect(lotes.getByText("bulk_202607").closest("tr")).toHaveTextContent("Fallida");
    expect(lotes.getByText("bulk_202608").closest("tr")).toHaveTextContent("Sin terminar");
    expect(lotes.getByText("bulk_202609").closest("tr")).toHaveTextContent("Completada");
  });

  it("una fuente apagada a propósito sale como apagada y no como degradada", () => {
    montar([fuente("placsp"), fuente("pscp", { status: "disabled", lag_hours: 900, is_disabled: true })], 1, 1);

    expect(screen.getByText(CUMPLEN)).toBeInTheDocument();
    const fila = screen.getByText("pscp").closest("tr");
    expect(fila).toHaveTextContent("Apagada");
    expect(fila).not.toHaveTextContent("900 h");
  });

  it("sin lotes no pinta la sección de cargas históricas", () => {
    montar([fuente("placsp")], 1, 1);
    expect(screen.queryByText("Cargas históricas")).not.toBeInTheDocument();
  });

  it("solo con lotes no afirma que las fuentes cumplen el SLA", () => {
    // Cero fuentes vivas no es «todas al día»: es que no hay ninguna que medir.
    montar([fuente("bulk_202609", { is_backfill: true })], 0, 0);

    expect(screen.queryByText(CUMPLEN)).not.toBeInTheDocument();
    expect(screen.getByText("Aún no hay fuentes con actividad registrada")).toBeInTheDocument();
    expect(screen.getByRole("table", LOTES)).toBeInTheDocument();
  });
});
