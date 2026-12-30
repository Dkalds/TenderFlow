/** `_hooks/competidores-tabla.ts`: qué encuentra la búsqueda, cómo se ordena y qué identidades agrega el perfil. */
import { describe, it, expect } from "vitest";

import { drillDownExtraParams, drillDownIds, filterBySearch, sortCompetitors } from "../_hooks/competidores-tabla";

import { ACME, BETA, GAMMA, competitor } from "./competidores-fixtures";

describe("filterBySearch", () => {
  const grupo = competitor({
    nombre: "Holding XY",
    nif: "X00000000",
    nifs: ["X00000000", "Y99999999"],
    nombres_variantes: ["XY Servicios SL", "XY Tecnología"],
  });

  it("devuelve la lista intacta sin término de búsqueda", () => {
    const items = [ACME, BETA];
    expect(filterBySearch(items, "")).toBe(items);
  });

  it.each([
    ["por nombre, sin distinguir mayúsculas", "acme", [ACME]],
    // Buscar el CIF de una filial tiene que devolver el grupo, no cero resultados.
    ["el grupo, por el NIF de cualquiera de sus identidades", "Y99999999", [grupo]],
    ["el grupo, por una variante de nombre", "xy tecnolog", [grupo]],
    ["nada, si nada casa", "zzz", []],
  ])("encuentra %s", (_, termino, encontrados) => {
    expect(filterBySearch([grupo, ACME, BETA], termino)).toEqual(encontrados);
  });
});

describe("sortCompetitors", () => {
  const items = [GAMMA, ACME, BETA];

  it.each([
    ["texto por locale", "nombre", "asc", [ACME, BETA, GAMMA]],
    ["texto en el otro sentido", "nombre", "desc", [GAMMA, BETA, ACME]],
    ["números como números", "count", "asc", [BETA, GAMMA, ACME]],
    ["como cero las métricas ausentes", "contratos_por_anio", "asc", [GAMMA, BETA, ACME]],
  ] as const)("ordena %s, sin mutar la entrada", (_, clave, sentido, orden) => {
    expect(sortCompetitors(items, clave, sentido)).toEqual(orden);
    expect(items).toEqual([GAMMA, ACME, BETA]);
  });
});

describe("drill-down de un competidor agrupado", () => {
  it.each([
    ["sin empresa seleccionada", null, [], {}],
    ["una identidad suelta no manda empresa_ids", competitor({ nombre: "S", empresa_id: 42 }), [42], {}],
    [
      "un grupo deduplica empresa_id y manda la lista separada por comas",
      competitor({ nombre: "G", empresa_id: 7, empresa_ids: [7, 8, 9] }),
      [7, 8, 9],
      { empresa_ids: "7,8,9" },
    ],
  ])("%s", (_, empresa, ids, params) => {
    expect(drillDownIds(empresa)).toEqual(ids);
    expect(drillDownExtraParams(ids)).toEqual(params);
  });
});
