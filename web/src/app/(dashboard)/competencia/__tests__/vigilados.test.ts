/** `_hooks/vigilados.ts`: el cruce por identidad entre lo que vigilas y el mapa. */
import { describe, it, expect } from "vitest";

import { esVigilada, idsVigiladas } from "../_hooks/vigilados";

import { ACME, GAMMA, competitor } from "./competidores-fixtures";

describe("idsVigiladas y esVigilada", () => {
  const ids = idsVigiladas({
    desde: "2026-09-09",
    dias: 30,
    senales_truncadas: false,
    empresas: [
      { empresa_id: 7, nombre: "Ejemplo Digital", adjudicaciones: 3, importe: 1_200_000 },
      { empresa_id: 8, nombre: "Norte Sistemas", adjudicaciones: 0, importe: 0 },
    ],
  });

  it("los ids de las empresas vigiladas", () => {
    expect([...ids]).toEqual([7, 8]);
    expect(idsVigiladas(undefined).size).toBe(0);
  });

  it.each([
    ["por la identidad principal", competitor({ nombre: "A", empresa_id: 7 }), true],
    ["por cualquiera del grupo", competitor({ nombre: "G", empresa_id: 1, empresa_ids: [1, 8] }), true],
    ["no con otra empresa", ACME, false],
    ["no sin identidad en el maestro", GAMMA, false],
  ])("cruza %s", (_, empresa, vigilada) => {
    expect(esVigilada(empresa, ids)).toBe(vigilada);
  });
});
