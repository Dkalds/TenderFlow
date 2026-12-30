import { describe, it, expect } from "vitest";
import { CHART_SERIES, getSeriesColor, getEstadoChartColor, ESTADO_CHART_COLOR } from "@/lib/chart-colors";

const N = CHART_SERIES.length;

describe("getSeriesColor", () => {
  it.each([
    [0, 0],
    [N, 0],
    [N + 1, 1],
    [-1, N - 1],
  ])("el índice %i da la vuelta a la paleta y cae en el %i", (indice, posicion) => {
    expect(getSeriesColor(indice)).toBe(CHART_SERIES[posicion]);
  });

  it("la paleta son colores hsl", () => {
    for (const color of CHART_SERIES) expect(color).toMatch(/^hsl\(/);
  });
});

describe("getEstadoChartColor", () => {
  // La API manda el código; la tabla está indexada por la etiqueta.
  it.each([
    ["Adjudicada", "Adjudicada"],
    ["Publicada", "Publicada"],
    ["PUB", "Publicada"],
    ["ADJ", "Adjudicada"],
    ["AGR", "Publicación agregada"],
  ])("%s lleva el color de «%s»", (estado, etiqueta) => {
    expect(getEstadoChartColor(estado)).toBe(ESTADO_CHART_COLOR[etiqueta]);
  });

  it("da colores distintos a estados distintos", () => {
    const colores = ["PUB", "EV", "ADJ", "RES", "ANUL"].map(getEstadoChartColor);
    expect(new Set(colores).size).toBe(colores.length);
    expect(getEstadoChartColor("AGR")).not.toBe(getEstadoChartColor("PUB"));
  });

  it.each(["UNKNOWN_STATE", null, undefined])("%s cae en el primer color de la paleta", (estado) => {
    expect(getEstadoChartColor(estado)).toBe(CHART_SERIES[0]);
  });
});
