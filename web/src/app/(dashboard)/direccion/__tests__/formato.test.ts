/** Cómo se escriben los cortes de Dirección: llegan hechos (ADR-014) y aquí ganan unidad y enlace. */
import { expect, it } from "vitest";

import { enlaceDeCorte, formatoIntervalo } from "../_lib/formato";

it("formatoIntervalo redondea a puntos enteros", () => {
  expect(formatoIntervalo(0.231, 0.882)).toBe("23–88 %");
});

it.each([
  ["organo", "Ayuntamiento de Soria", "/mercado?vista=organos&organo_q=Ayuntamiento%20de%20Soria"],
  ["tecnologia", "SAP", "/mercado?vista=tecnologias&tecnologia=SAP"],
  ["tramo_importe", "hasta_100k", null],
  ["organo", "sin clasificar", null],
] as const)("el corte %s «%s» enlaza a %s", (corte, clave, destino) => {
  expect(enlaceDeCorte(corte, clave)).toBe(destino);
});
