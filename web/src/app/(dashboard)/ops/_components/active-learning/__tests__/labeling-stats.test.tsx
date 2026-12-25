/**
 * Las cifras del etiquetado salen de `GET /feedback/stats` tal como lo publica
 * el contrato: `total`, `positivos`, `negativos` y `last_feedback_at`. La
 * pantalla leía `total_labels`, `pct_relevant` y `last_updated`, que la API no
 * ha servido nunca, así que «Etiquetas totales» y la fecha de la última
 * salían siempre vacías.
 */
import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import type { FeedbackStats } from "@/hooks/use-feedback";
import { LabelingStats } from "../labeling-stats";

const STATS: FeedbackStats = {
  total: 57,
  positivos: 40,
  negativos: 17,
  last_feedback_at: "2026-09-27T10:00:00+00:00",
};

function celda(rotulo: string) {
  return screen.getByText(rotulo).closest("[data-slot='stat-cell']");
}

describe("Estadísticas del etiquetado", () => {
  it("«Etiquetas totales» es el total de /feedback/stats", () => {
    render(<LabelingStats stats={STATS} statsLoading={false} queueSize={20} queueLoading={false} />);

    expect(celda("Etiquetas totales")).toHaveTextContent("57");
  });

  it("dice cuándo se puso la última etiqueta, y «—» si no hay ninguna", () => {
    const { rerender } = render(
      <LabelingStats stats={STATS} statsLoading={false} queueSize={20} queueLoading={false} />,
    );
    expect(celda("Última etiqueta")).not.toHaveTextContent("—");

    rerender(
      <LabelingStats
        stats={{ ...STATS, total: 0, last_feedback_at: null }}
        statsLoading={false}
        queueSize={20}
        queueLoading={false}
      />,
    );
    expect(celda("Última etiqueta")).toHaveTextContent("—");
  });

  it("no enseña un porcentaje de relevantes que la API no calcula", () => {
    render(<LabelingStats stats={STATS} statsLoading={false} queueSize={20} queueLoading={false} />);

    expect(screen.queryByText(/relevantes/i)).toBeNull();
  });
});
