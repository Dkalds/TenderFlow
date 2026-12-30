import type { ComponentProps } from "react";
import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { ModelInfoCard } from "../model-info-card";

const NINGUNA_ACTIVA = /Ninguna versión está activa/;
const SIN_MODELO = /Aún no hay un modelo registrado/;
const V3 = { version: 3, trained_at: "2026-10-01T10:00:00+00:00" };

function pintar(modelos: Pick<ComponentProps<typeof ModelInfoCard>, "activeModel" | "ultimaRegistrada">) {
  render(<ModelInfoCard {...modelos} metric={null} metricTrend={null} feedbacksSinceTrain={12} />);
}

// Ni «sin modelo activo» ni «sin modelo registrado» se arreglan etiquetando.
describe("ModelInfoCard", () => {
  it("con versiones registradas y ninguna activa, dice cuál fue la última", () => {
    pintar({ activeModel: null, ultimaRegistrada: V3 });

    expect(screen.getByText(NINGUNA_ACTIVA)).toBeInTheDocument();
    expect(screen.getByText("v3")).toBeInTheDocument();
    expect(screen.queryByText(SIN_MODELO)).not.toBeInTheDocument();
  });

  it("sin ninguna versión, no manda a etiquetar", () => {
    pintar({ activeModel: null, ultimaRegistrada: null });

    expect(screen.getByText(SIN_MODELO)).toHaveTextContent(/se entrena solo/);
    expect(screen.queryByText(NINGUNA_ACTIVA)).not.toBeInTheDocument();
  });

  it("con modelo activo enseña su versión y no el aviso", () => {
    pintar({ activeModel: { ...V3, metrics: {} }, ultimaRegistrada: V3 });

    expect(screen.getByText("v3")).toBeInTheDocument();
    expect(screen.queryByText(NINGUNA_ACTIVA)).not.toBeInTheDocument();
  });
});
