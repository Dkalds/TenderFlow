import { describe, it, expect } from "vitest";
import { CHART_SERIES, getSeriesTextClass } from "@/lib/chart-colors";

const N = CHART_SERIES.length;

describe("getSeriesTextClass", () => {
  it.each([
    [0, 0],
    [N, 0],
    [N + 1, 1],
    [-1, N - 1],
  ])("el índice %i da la vuelta a la paleta y cae en el %i", (indice, posicion) => {
    expect(getSeriesTextClass(indice)).toBe(`text-[${CHART_SERIES[posicion]}]`);
  });

  it("la paleta son colores hsl", () => {
    for (const color of CHART_SERIES) expect(color).toMatch(/^hsl\(/);
  });
});
