/** La regla de este módulo: un porcentaje cuyo denominador no se conoce no se publica. */
import { describe, expect, it } from "vitest";
import { celdaSalud, celdaSaludPorPct, valorOEmpty } from "@/lib/cobertura";
import { EMPTY, formatCurrency, formatPercent } from "@/lib/utils";

describe("celdaSalud", () => {
  it.each([
    [
      "publica con cobertura suficiente, y la deja al pie junto a la glosa",
      { base: 150000, universo: 170000, cobertura_pct: 88.2, umbral_pct: 50, suficiente: true },
      { value: "41,5%", hint: "adjudicaciones con 1 oferta · cobertura 88,2%" },
    ],
    [
      "se abstiene con cobertura insuficiente, y dice cuánta hay",
      { base: 5780, universo: 170000, cobertura_pct: 3.4, umbral_pct: 50, suficiente: false },
      { value: EMPTY, hint: "solo 3,4% de las adjudicaciones traen el dato" },
    ],
    [
      "no confunde «cobertura 0 %» con «cobertura sin medir»",
      { cobertura_pct: 0, suficiente: false },
      { value: EMPTY, hint: "solo 0,0% de las adjudicaciones traen el dato" },
    ],
    [
      "se abstiene si la cobertura no está medida",
      undefined,
      { value: EMPTY, hint: "sin cobertura medida del dato de origen" },
    ],
    [
      // Lo que manda un backend anterior al campo.
      "un `suficiente` ausente no autoriza a publicar",
      { cobertura_pct: 90 },
      { value: EMPTY, hint: "solo 90,0% de las adjudicaciones traen el dato" },
    ],
  ])("%s", (_caso, cobertura, celda) => {
    expect(celdaSalud(41.5, cobertura, "adjudicaciones con 1 oferta")).toEqual(celda);
  });
});

describe("celdaSaludPorPct", () => {
  // 50 es `UMBRAL_COBERTURA_PCT` de `services/analytics/overview.py`, no uno más laxo.
  it.each([
    [55, undefined, "12,4%"],
    [50, undefined, "12,4%"],
    [49.9, undefined, EMPTY],
    [55, 60, EMPTY],
    [null, undefined, EMPTY],
    [undefined, undefined, EMPTY],
  ])("con cobertura %s y umbral %s publica «%s»", (cobertura, umbral, value) => {
    expect(celdaSaludPorPct(12.4, cobertura, "glosa", umbral).value).toBe(value);
  });

  it("al abstenerse dice cuánta cobertura hay", () => {
    expect(celdaSaludPorPct(12.4, 49.9, "glosa").hint).toBe("solo 49,9% de las adjudicaciones traen el dato");
  });
});

describe("valorOEmpty", () => {
  it("formatea lo que existe, también un cero real", () => {
    expect(valorOEmpty(1200, formatCurrency)).toBe(formatCurrency(1200));
    expect(valorOEmpty(0, formatPercent)).toBe(formatPercent(0));
  });

  it("no convierte la ausencia en cero", () => {
    expect(valorOEmpty(null, formatCurrency)).toBe(EMPTY);
    expect(valorOEmpty(undefined, formatPercent)).toBe(EMPTY);
  });
});
