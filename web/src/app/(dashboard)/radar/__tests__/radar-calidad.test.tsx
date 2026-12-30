import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";

/**
 * Lo que decide la franja: cuándo existe, qué banda encabeza y que el detalle
 * está plegado. La regla del umbral es de `RadarQualityNota` y se prueba allí.
 */

const metricsState: { data?: { radar_quality?: unknown } } = {};
vi.mock("@/hooks/use-pursuits", () => ({ usePursuitMetrics: () => metricsState }));

import { RadarCalidad } from "../_components/radar-calidad";

const CALIENTE = {
  banda: "Caliente",
  abiertas: 16,
  cerradas: 12,
  ganadas: 8,
  perdidas: 4,
  resueltas: 12,
  precision: 8 / 12,
  tasa_cierre: 0.75,
  suficiente: true,
};

function pintar(bandas: object[]) {
  metricsState.data = {
    radar_quality: {
      minimo_por_banda: 10,
      ventana_desde: "2026-06-01T00:00:00Z",
      ventana_hasta: "2026-08-31T00:00:00Z",
      ventana_origen: "historico_observado",
      bandas,
      pursuits_con_banda: 21,
      pursuits_total: 40,
      cobertura_pct: 52.5,
    },
  };
  return render(<RadarCalidad />);
}

describe("franja de calidad del Radar", () => {
  it("encabeza con la precisión de la Caliente y despliega el detalle por bandas a petición", () => {
    pintar([CALIENTE]);

    expect(screen.getByText(/Precisión de la banda Caliente en tu organización/)).toBeInTheDocument();
    expect(screen.getByText("8/12")).toBeInTheDocument();

    const boton = screen.getByRole("button", { name: /Ver todas las bandas/ });
    expect(boton).toHaveAttribute("aria-expanded", "false");
    // La ventana y la cobertura viven en el resumen: plegado, no se leen.
    expect(screen.getByText(/Ventana 1 jun 2026 → 31 ago 2026/)).not.toBeVisible();

    fireEvent.click(boton);
    expect(screen.getByRole("button", { name: /Ocultar bandas/ })).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText(/Ventana 1 jun 2026 → 31 ago 2026/)).toBeVisible();
    expect(screen.getByText(/21 de 40 oportunidades guardan la banda/)).toBeVisible();
  });

  it("por debajo del mínimo enseña la base en vez de un porcentaje", () => {
    pintar([{ ...CALIENTE, resueltas: 3, ganadas: 1, perdidas: 2, cerradas: 3, precision: null, suficiente: false }]);

    expect(screen.getByText("sin datos suficientes")).toBeInTheDocument();
    expect(screen.queryByText(/%/)).not.toBeInTheDocument();
  });

  it("con bandas pero ninguna Caliente no inventa la frase de la Caliente", () => {
    pintar([{ ...CALIENTE, banda: "Tibia" }]);

    expect(screen.queryByText(/Precisión de la banda Caliente/)).not.toBeInTheDocument();
    expect(screen.getByText(/Ninguna oportunidad abierta desde la banda Caliente/)).toBeInTheDocument();
  });

  it("sin ninguna banda sellada, o sin métrica en la respuesta, no ocupa sitio", () => {
    expect(pintar([]).container).toBeEmptyDOMElement();

    metricsState.data = {};
    expect(render(<RadarCalidad />).container).toBeEmptyDOMElement();
  });
});
