/**
 * `filterParamsFromSearch` es la lectura del ámbito que hace el servidor, y
 * tiene que coincidir con la de `useFilterParams` en el navegador vía nuqs. Si
 * divergen, el prefetch de `resumen/page.tsx` hidrata una clave que ningún hook
 * lee: el servidor paga la petición y el cliente la repite. Por eso cada URL
 * pasa por las dos vías, el hook real incluido.
 */
import { expect, it, vi } from "vitest";
import { renderHook } from "@testing-library/react";
import { withNuqsTestingAdapter } from "nuqs/adapters/testing";

vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams() }));

import { contarFiltros } from "@/app/(dashboard)/detalle/_hooks/use-busqueda-listado";
import { useFilterParams } from "@/lib/filters";
import { filterParamsFromSearch, filtersToParams } from "@/lib/filter-params";

it.each<[string, Record<string, string>]>([
  ["", {}],
  ["?tecnologia=SAP", { tecnologia: "SAP" }],
  ["?tecnologia=SAP,Oracle&ccaa=MD,CT", { tecnologia: "SAP,Oracle", ccaa: "MD,CT" }],
  ["?q=erp%20sanitario&estado=PUB,EV", { q: "erp sanitario", estado: "PUB,EV" }],
  ["?estado=PUB,EV&solo_abiertas=true", { estado: "PUB,EV", solo_abiertas: "true" }],
  [
    "?fecha_desde=2026-01-01&fecha_hasta=2026-06-30&importe_min=50000",
    { fecha_desde: "2026-01-01", fecha_hasta: "2026-06-30", importe_min: "50000" },
  ],
  ["?fecha_hasta=2026-06-30", { fecha_hasta: "2026-06-30" }],
  // Los tres que solo aplica el listado, con los nombres de GET /licitaciones.
  [
    "?procedimiento=1,9&provincia=Sevilla&importe_max=500000",
    { procedimiento: "1,9", provincia: "Sevilla", importe_max: "500000" },
  ],
  // `importe_min=0` es un filtro, no una ausencia.
  ["?importe_min=0&importe_max=1.5e5", { importe_min: "0", importe_max: "150000" }],
  // Un importe que no es un número, o negativo, no viaja: la API respondería 422.
  ["?importe_min=abc&importe_max=1e999&q=sap", { q: "sap" }],
  ["?importe_min=-5", {}],
  // Lo que no es del ámbito, o está apagado, se ignora.
  ["?solo_abiertas=false&comparar=true&rango_b_desde=2025-01-01&vista=organos", {}],
  ["?tecnologia=&ccaa=&q=", {}],
  // Con la clave repetida gana el primer valor.
  ["?tecnologia=SAP&tecnologia=Oracle&ccaa=MD", { tecnologia: "SAP", ccaa: "MD" }],
])("el servidor y el navegador leen lo mismo de «%s»", (search, params) => {
  const { result } = renderHook(() => useFilterParams(), {
    wrapper: withNuqsTestingAdapter({ searchParams: search }),
  });
  expect(result.current).toEqual(params);
  expect(filterParamsFromSearch(new URLSearchParams(search))).toEqual(params);
});

it("filtersToParams omite los filtros vacíos y los del listado que la pantalla no declara", () => {
  const rango = { desde: null, hasta: null };
  const vacio = { q: "", rango, estados: [], ccaas: [], tecnologias: [], importeMin: null, soloAbiertas: false };
  expect(filtersToParams(vacio)).toEqual({});
});

it("contarFiltros cuenta el periodo una vez aunque viaje en dos parámetros", () => {
  expect(contarFiltros({ fecha_desde: "2026-01-01", fecha_hasta: "2026-06-30", provincia: "Sevilla" })).toBe(2);
  expect(contarFiltros({})).toBe(0);
});
