import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import type { FeedbackStats } from "@/hooks/use-feedback";
import { LabelingStats } from "../labeling-stats";

function pintar(cambios: Partial<FeedbackStats> = {}) {
  const stats = { total: 57, positivos: 40, negativos: 17, last_feedback_at: "2026-09-27T10:00:00+00:00", ...cambios };
  render(<LabelingStats stats={stats} statsLoading={false} queueSize={20} queueLoading={false} />);
}

function celda(rotulo: string) {
  return screen.getByText(rotulo).closest("[data-slot='stat-cell']");
}

describe("Estadísticas del etiquetado", () => {
  it("da el total y la fecha de la última, sin un porcentaje que la API no calcula", () => {
    pintar();

    expect(celda("Etiquetas totales")).toHaveTextContent("57");
    expect(celda("Última etiqueta")).not.toHaveTextContent("—");
    expect(screen.queryByText(/relevantes/i)).toBeNull();
  });

  it("sin ninguna etiqueta, la fecha es «—»", () => {
    pintar({ total: 0, last_feedback_at: null });

    expect(celda("Última etiqueta")).toHaveTextContent("—");
  });
});
