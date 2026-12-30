/**
 * Los hooks de `lib/filters.ts`: que el ámbito vuelva entero después de pasar por
 * la URL y viaje en los enlaces. Las funciones puras están en
 * `filters.property.test.ts` y la derivación a la API, en `filter-params.test.tsx`.
 */
import { describe, it, expect, vi } from "vitest";
import { renderHook, act, waitFor } from "@testing-library/react";
import { withNuqsTestingAdapter } from "nuqs/adapters/testing";

// `useFiltersQueryString` lee `useSearchParams` de next/navigation, no de nuqs.
const url = vi.hoisted(() => ({ query: "" }));
vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams(url.query) }));

import {
  EMPTY_SCOPE,
  type FiltersState,
  mergeFiltersIntoPath,
  useFilters,
  useFiltersQueryString,
  useScopeSnapshot,
  useWithFilters,
} from "@/lib/filters";

/** Aplica acciones sobre un hook de ámbito y devuelve las query strings que escribió. */
async function urlsTras<T>(hook: () => T, acciones: (resultado: T) => void, searchParams = ""): Promise<string[]> {
  const onUrlUpdate = vi.fn();
  const { result, unmount } = renderHook(hook, { wrapper: withNuqsTestingAdapter({ searchParams, onUrlUpdate }) });
  await act(async () => acciones(result.current));
  await waitFor(() => expect(onUrlUpdate).toHaveBeenCalled());
  unmount();
  return onUrlUpdate.mock.calls.map(([{ queryString }]) => queryString);
}

const urlTras = async (acciones: (filtros: FiltersState) => void) => (await urlsTras(useFilters, acciones)).at(-1)!;

/** Lee el ámbito que una query string representa. */
function leerFiltros(searchParams: string): FiltersState {
  return renderHook(() => useFilters(), { wrapper: withNuqsTestingAdapter({ searchParams }) }).result.current;
}

const SIN_AMBITO = {
  q: "",
  rango: { desde: null, hasta: null },
  estados: [],
  ccaas: [],
  tecnologias: [],
  importeMin: null,
  soloAbiertas: false,
  procedimientos: [],
  provincias: [],
  importeMax: null,
};

const AMBITO_COMPLETO = (filtros: FiltersState): void => {
  // Acentos, espacios y `&`: lo que un serializador descuidado rompe o trunca.
  filtros.setQ("obras hidráulicas & señalización");
  filtros.setEstados(["PUB", "ADJ"]);
  filtros.setCcaas(["Madrid", "Castilla-La Mancha"]);
  filtros.setTecnologias(["IA", "Cloud"]);
  filtros.setImporteMin(150_000);
  filtros.setSoloAbiertas(true);
  filtros.setProcedimientos(["1", "9"]);
  filtros.setProvincias(["Madrid", "Toledo"]);
  filtros.setImporteMax(900_000);
  filtros.setRango({ desde: "2026-01-01", hasta: "2026-06-30" });
};

describe("useFilters · ida y vuelta por la URL", () => {
  it("los once parámetros del ámbito vuelven idénticos", async () => {
    expect(leerFiltros(await urlTras(AMBITO_COMPLETO))).toMatchObject({
      q: "obras hidráulicas & señalización",
      estados: ["PUB", "ADJ"],
      ccaas: ["Madrid", "Castilla-La Mancha"],
      tecnologias: ["IA", "Cloud"],
      importeMin: 150_000,
      soloAbiertas: true,
      procedimientos: ["1", "9"],
      provincias: ["Madrid", "Toledo"],
      importeMax: 900_000,
      rango: { desde: "2026-01-01", hasta: "2026-06-30" },
    });
  });

  it("un importe mínimo de 0 sobrevive y no se lee como «sin importe»", async () => {
    expect(leerFiltros(await urlTras((f) => f.setImporteMin(0))).importeMin).toBe(0);
  });

  it.each<[string, (filtros: FiltersState) => void]>([
    ["resetFilters", (f) => f.resetFilters()],
    [
      "vaciar cada filtro con su setter",
      (f) => {
        f.setQ("");
        f.setEstados([]);
        f.setCcaas([]);
        f.setTecnologias([]);
        f.setImporteMin(null);
        // Apagado no viaja como «false».
        f.setSoloAbiertas(false);
        f.setProcedimientos([]);
        f.setProvincias([]);
        f.setImporteMax(null);
        f.setRango({ desde: null, hasta: null });
      },
    ],
  ])("%s deja la URL sin ninguna clave del ámbito", async (_caso, vaciar) => {
    const qs = await urlTras((f) => {
      AMBITO_COMPLETO(f);
      vaciar(f);
    });
    expect(qs).toBe("");
    expect(leerFiltros(qs)).toMatchObject(SIN_AMBITO);
  });

  it("vaciar un filtro con null quita su clave de la URL y no toca las demás", async () => {
    const urls = await urlsTras(
      useFilters,
      (f) => {
        f.setImporteMin(null);
        f.setRango({ desde: null, hasta: null });
      },
      "?q=obras&importe_min=5000&fecha_desde=2024-01-01&fecha_hasta=2024-02-01",
    );
    expect(urls.at(-1)).toBe("?q=obras");
  });

  it("el ámbito sobrevive a un enlace que ya trae su propia query", async () => {
    const href = mergeFiltersIntoPath("/mercado?vista=tiempo", await urlTras((f) => f.setTecnologias(["SAP"])));
    expect(href).toBe("/mercado?tecnologia=SAP&vista=tiempo");
    expect(leerFiltros(href.split("?")[1]).tecnologias).toEqual(["SAP"]);
  });
});

describe("el ámbito en los enlaces", () => {
  it.each([
    ["solo lleva las claves del ámbito", "q=obras&estado=PUB&foo=bar", "?q=obras&estado=PUB"],
    ["vacía sin filtros activos", "", ""],
  ])("useFiltersQueryString: %s", (_caso, query, esperado) => {
    url.query = query;
    expect(renderHook(() => useFiltersQueryString()).result.current).toBe(esperado);
  });

  it("useWithFilters añade el ámbito a una ruta limpia y respeta la que trae su query", () => {
    url.query = "q=obras";
    const { result } = renderHook(() => useWithFilters());
    expect(result.current("/detalle")).toBe("/detalle?q=obras");
    expect(result.current("/detalle?lic=ABC")).toBe("/detalle?lic=ABC");
  });
});

describe("useScopeSnapshot", () => {
  it("lee los once parámetros crudos, incluidos los que useFilters deriva", () => {
    const { result } = renderHook(() => useScopeSnapshot(), {
      wrapper: withNuqsTestingAdapter({ searchParams: "?q=obras&estado=PUB,ADJ&solo_abiertas=true" }),
    });
    expect(result.current.snapshot).toEqual({
      ...EMPTY_SCOPE,
      q: "obras",
      estado: "PUB,ADJ",
      solo_abiertas: "true",
    });
  });

  it("restaurar una instantánea es UNA sola actualización de URL", async () => {
    // Con los setters sueltos, deshacer daría once entradas de historial y once refetch.
    const cambios = { q: "grúas", ccaa: "Galicia", importe_min: "80000" };
    const urls = await urlsTras(useScopeSnapshot, ({ applySnapshot }) => applySnapshot({ ...EMPTY_SCOPE, ...cambios }));
    expect(urls).toHaveLength(1);
    expect(Object.fromEntries(new URLSearchParams(urls[0]))).toEqual(cambios);
  });
});
