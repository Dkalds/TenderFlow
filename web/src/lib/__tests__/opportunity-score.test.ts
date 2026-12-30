import { describe, expect, it } from "vitest";

import { opportunityScore, urgency } from "../opportunity-score";

describe("urgency", () => {
  it.each([
    ["vence hoy", 0, 1],
    ["ya venció", -10, 1],
    ["en el límite del horizonte", 180, 0],
    ["a medio horizonte", 90, 0.5],
    ["sin fecha", null, 0],
  ])("%s", (_caso, dias, esperada) => {
    expect(urgency(dias, 180)).toBeCloseTo(esperada, 5);
  });
});

describe("opportunityScore", () => {
  const puntuar = (riesgoCambio: number | null, importe: number | null, diasRestantes: number) =>
    opportunityScore({ riesgoCambio, importe, diasRestantes, horizonteDias: 180 });

  it("sin riesgo o sin importe es 0: no prioriza a ciegas", () => {
    expect(puntuar(null, 1_000_000, 10)).toBe(0);
    expect(puntuar(0.9, null, 10)).toBe(0);
  });

  it("es riesgo × importe × urgencia: gana el inminente de riesgo al grande y seguro", () => {
    expect(puntuar(0.5, 1_000_000, 90)).toBeCloseTo(0.5 * 1_000_000 * 0.5, 5);
    expect(puntuar(0.8, 500_000, 10)).toBeGreaterThan(puntuar(0.1, 5_000_000, 170));
  });
});
