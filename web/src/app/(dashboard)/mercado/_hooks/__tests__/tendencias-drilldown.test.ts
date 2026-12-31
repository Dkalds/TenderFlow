/** Tendencias (RFC ux-tendencias #1, #3) y Tendencias CPV (RFC #1). */
import { renderHook } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

const h = vi.hoisted(() => ({ trends: {} as unknown }));
vi.mock("@/hooks/use-filtered-query", () => ({
  useFilteredQuery: ([, recurso]: string[]) => ({
    data: recurso === "trends" ? h.trends : undefined,
    isLoading: false,
    error: null,
    refetch: vi.fn(),
  }),
}));

import { heatmapFromCells, mesHref, useTendenciasView } from "../use-tendencias-view";
import { esCpvPrevisible, resolverForecastCpv } from "../use-tendencias-cpv-view";

/**
 * La web se despliega antes que la API: una respuesta sin `fuentes_comparadas`
 * trae una variación que mezcla fuentes nuevas y no se puede enseñar.
 */
const VARIACION = { variacion_licitaciones: 30.2, variacion_importe: 1002.4 };
it.each([
  ["las nombra", { ...VARIACION, fuentes_comparadas: ["pscp"] }, 30.2, 1002.4],
  ["no las nombra", VARIACION, null, null],
])("la variación solo se da si la API %s", (_caso, trends, licitaciones, importe) => {
  h.trends = trends;
  const { result } = renderHook(() => useTendenciasView());
  expect([result.current.yoyCount, result.current.yoyImporte]).toEqual([licitaciones, importe]);
});

describe("heatmapFromCells", () => {
  it("pinta los valores del cruce, no una distribución repartida (ADR-014)", () => {
    const hm = heatmapFromCells([
      { row: "2026-02", col: "PUB", value: 10 },
      { row: "2026-01", col: "ADJ", value: 3 },
      { row: "2026-01", col: "PUB", value: 1 },
    ])!;
    // Los estados, por volumen total: PUB (11) antes que ADJ (3).
    expect(hm).toMatchObject({ meses: ["2026-01", "2026-02"], estados: ["PUB", "ADJ"], maxVal: 10 });
    expect(hm.valores.get("2026-01|ADJ")).toBe(3);
    // Un mes sin ese estado es 0 de verdad, no la proporción global.
    expect(hm.valores.get("2026-02|ADJ")).toBeUndefined();
  });

  it("sin celdas no hay heatmap", () => {
    expect(heatmapFromCells([])).toBeNull();
    expect(heatmapFromCells(undefined)).toBeNull();
  });
});

it.each([
  ["2026-02", undefined, "fecha_desde=2026-02-01&fecha_hasta=2026-02-28"],
  ["2028-02", undefined, "fecha_desde=2028-02-01&fecha_hasta=2028-02-29"],
  ["2026-12", undefined, "fecha_desde=2026-12-01&fecha_hasta=2026-12-31"],
  ["2026-01", "ADJ", "fecha_desde=2026-01-01&fecha_hasta=2026-01-31&estado=ADJ"],
])("mesHref(%s, %s) cubre el mes entero, cerradas incluidas", (mes, estado, query) => {
  expect(mesHref(mes, estado)).toBe(`/detalle?${query}&historico=1`);
});

describe("previsión por CPV", () => {
  it.each([
    ["72267100", true],
    ["72267100-4", true],
    ["72", false],
    ["722671%", false],
  ])("solo son previsibles los CPV de ocho dígitos: %s, %s", (cpv, previsible) => {
    expect(esCpvPrevisible(cpv)).toBe(previsible);
  });

  it("arranca en el primer CPV pintado, respeta la elección y el «mercado entero»", () => {
    const opciones = ["72267100", "48000000"];
    expect(resolverForecastCpv(undefined, opciones)).toBe("72267100");
    expect(resolverForecastCpv("48000000", opciones)).toBe("48000000");
    expect(resolverForecastCpv(null, opciones)).toBeNull();
  });

  it("si el CPV elegido deja de estar pintado, vuelve al primero (o a global)", () => {
    expect(resolverForecastCpv("99999999", ["72267100"])).toBe("72267100");
    expect(resolverForecastCpv("99999999", [])).toBeNull();
  });
});
