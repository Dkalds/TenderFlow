/** `_hooks/competidores-tabla.ts`: qué encuentra la búsqueda y qué identidades agrega el perfil. */
import { describe, it, expect } from "vitest";

import { drillDownIds, filterBySearch } from "../_hooks/competidores-tabla";

import { ACME, BETA, competitor } from "./competidores-fixtures";

describe("filterBySearch", () => {
  const grupo = competitor({
    nombre: "Holding XY",
    nif: "X00000000",
    nifs: ["X00000000", "Y99999999"],
    nombres_variantes: ["XY Servicios SL", "XY Tecnología"],
  });

  const ute = competitor({ nombre: "TELEFONICA, S.A. - AVVALE, S.L." });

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
    // La tabla enseña «Telefónica y Avvale»; el registro, lo demás.
    ["por el nombre como se ve en la tabla", "telefónica y avvale", [ute]],
    ["por el nombre sin tildes", "xy tecnologia", [grupo]],
  ])("encuentra %s", (_, termino, encontrados) => {
    expect(filterBySearch([grupo, ACME, BETA, ute], termino)).toEqual(encontrados);
  });
});

it.each([
  ["sin empresa seleccionada", null, []],
  ["una identidad suelta", competitor({ nombre: "S", empresa_id: 42 }), [42]],
  ["un grupo, sin repetir", competitor({ nombre: "G", empresa_id: 7, empresa_ids: [7, 8, 9] }), [7, 8, 9]],
])("drillDownIds: %s", (_, empresa, ids) => {
  expect(drillDownIds(empresa)).toEqual(ids);
});
