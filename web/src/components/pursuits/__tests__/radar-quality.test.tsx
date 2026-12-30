import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { type RadarQuality, RadarQualityNota, RadarQualityResumen } from "@/components/pursuits/radar-quality";

/** ADR-014: por debajo del `minimo_por_banda` que trae el dato no se pinta un porcentaje. */
const CALIDAD = {
  minimo_por_banda: 10,
  ventana_desde: "2026-06-01T09:00:00Z",
  ventana_hasta: "2026-08-31T09:00:00Z",
  bandas: [
    { banda: "Caliente", ganadas: 8, resueltas: 12, precision: 8 / 12 },
    { banda: "Tibia", ganadas: 1, resueltas: 3, precision: null },
  ],
  pursuits_con_banda: 21,
  pursuits_total: 40,
} as RadarQuality;

describe("calidad del Radar", () => {
  it("dice la precisión de la banda con su denominador", () => {
    render(<RadarQualityNota calidad={CALIDAD} banda="Caliente" />);
    expect(screen.getByText(/Precisión de la banda Caliente en tu organización/)).toBeInTheDocument();
    expect(screen.getByText("8/12")).toBeInTheDocument();
  });

  it("por debajo del mínimo dice «sin datos suficientes» y cuánto falta, no un porcentaje", () => {
    render(<RadarQualityNota calidad={CALIDAD} banda="Tibia" />);
    expect(screen.getByText("sin datos suficientes")).toBeInTheDocument();
    expect(screen.queryByText(/%/)).not.toBeInTheDocument();
    expect(screen.getByText(/3 de 10 oportunidades resueltas necesarias/)).toBeInTheDocument();
  });

  it.each([
    ["sin métrica", null, "Caliente"],
    ["con una banda sin oportunidades", CALIDAD, "Descarte"],
  ] as const)("%s no pinta nada", (_caso, calidad, banda) => {
    const { container } = render(<RadarQualityNota calidad={calidad} banda={banda} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("el resumen declara la ventana y la cobertura", () => {
    render(<RadarQualityResumen calidad={CALIDAD} />);
    expect(screen.getByText(/Ventana 1 jun 2026 → 31 ago 2026/)).toBeInTheDocument();
    expect(screen.getByText(/21 de 40 oportunidades guardan la banda/)).toBeInTheDocument();
  });

  it("sin ninguna banda sellada explica por qué no hay métrica", () => {
    render(<RadarQualityResumen calidad={{ ...CALIDAD, bandas: [] }} />);
    expect(screen.getByText(/ninguna oportunidad guarda la banda/)).toBeInTheDocument();
  });
});
