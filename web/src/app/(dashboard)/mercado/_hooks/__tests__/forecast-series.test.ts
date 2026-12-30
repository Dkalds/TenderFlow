import { describe, expect, it } from "vitest";

import { modeloLabel, splitForecastSeries } from "../forecast-series";

describe("splitForecastSeries", () => {
  it("reparte cada punto en su serie y deja la otra en undefined", () => {
    // El discriminante llega SIN tilde: con «histórico» ningún punto pasado casaría.
    expect(
      splitForecastSeries([
        { mes: "2026-07", valor: 100, tipo: "historico" },
        // Una banda en un histórico pintaría incertidumbre donde no la hay.
        { mes: "2026-08", valor: 120, tipo: "historico", lower: 90, upper: 110 },
        { mes: "2026-09", valor: 130, tipo: "forecast", lower: 110, upper: 150 },
      ]),
    ).toEqual([
      { mes: "2026-07", historico: 100, forecast_val: undefined, lower: undefined, upper: undefined },
      { mes: "2026-08", historico: 120, forecast_val: undefined, lower: undefined, upper: undefined },
      { mes: "2026-09", historico: undefined, forecast_val: 130, lower: 110, upper: 150 },
    ]);
  });

  it("devuelve lista vacía si el endpoint aún no respondió", () => {
    expect(splitForecastSeries(undefined)).toEqual([]);
  });
});

/** Sin decir qué modelo la produjo, la banda se lee como un intervalo de confianza. */
it.each([
  ["holt-winters", "Holt-Winters (suavizado exponencial)"],
  ["regresion-lineal", "regresión lineal (de respaldo)"],
  // Otro motor que añada el backend sale en crudo.
  ["arima", "arima"],
  [null, null],
  [undefined, null],
])("modeloLabel(%j) es %j", (modelo, rotulo) => {
  expect(modeloLabel(modelo)).toBe(rotulo);
});
