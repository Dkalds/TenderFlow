import { describe, it, expect, vi } from "vitest";
import { snapshotFilters, applySnapshot } from "@/lib/saved-views";
import type { FilterValues, FiltersState } from "@/lib/filters";

const VACIOS: FilterValues = {
  q: "",
  rango: { desde: null, hasta: null },
  estados: [],
  ccaas: [],
  tecnologias: [],
  importeMin: null,
  soloAbiertas: false,
};

const LLENOS: FilterValues = {
  q: "software",
  rango: { desde: "2024-01-01", hasta: "2024-06-30" },
  estados: ["ADJ", "PUB"],
  ccaas: ["MD", "CT"],
  tecnologias: ["SAP"],
  importeMin: 50000,
  soloAbiertas: true,
  procedimientos: ["1"],
  provincias: ["Madrid"],
  importeMax: 5e5,
};

function aplicar(json: string) {
  const setters = {
    setQ: vi.fn(),
    setRango: vi.fn(),
    setEstados: vi.fn(),
    setCcaas: vi.fn(),
    setTecnologias: vi.fn(),
    setImporteMin: vi.fn(),
    setSoloAbiertas: vi.fn(),
    setProcedimientos: vi.fn(),
    setProvincias: vi.fn(),
    setImporteMax: vi.fn(),
  };
  applySnapshot(setters as unknown as FiltersState, json);
  return Object.fromEntries(Object.entries(setters).map(([nombre, setter]) => [nombre, setter.mock.calls]));
}

describe("snapshotFilters", () => {
  it("guarda todos los filtros puestos", () => {
    expect(JSON.parse(snapshotFilters(LLENOS))).toEqual(LLENOS);
  });

  it("los filtros propios del listado van sólo si están puestos", () => {
    expect(JSON.parse(snapshotFilters(VACIOS))).toEqual(VACIOS);
  });
});

describe("applySnapshot", () => {
  it("restaura cada filtro guardado", () => {
    expect(aplicar(snapshotFilters(LLENOS))).toEqual({
      setQ: [[LLENOS.q]],
      setRango: [[LLENOS.rango]],
      setEstados: [[LLENOS.estados]],
      setCcaas: [[LLENOS.ccaas]],
      setTecnologias: [[LLENOS.tecnologias]],
      setImporteMin: [[LLENOS.importeMin]],
      setSoloAbiertas: [[true]],
      setProcedimientos: [[LLENOS.procedimientos]],
      setProvincias: [[LLENOS.provincias]],
      setImporteMax: [[LLENOS.importeMax]],
    });
  });

  it("lo que la vista no guardó se apaga, también en las anteriores a que el filtro existiera", () => {
    expect(aplicar("{}")).toEqual({
      setQ: [[""]],
      setRango: [[{ desde: null, hasta: null }]],
      setEstados: [[[]]],
      setCcaas: [[[]]],
      setTecnologias: [[[]]],
      setImporteMin: [[null]],
      setSoloAbiertas: [[false]],
      setProcedimientos: [[[]]],
      setProvincias: [[[]]],
      setImporteMax: [[null]],
    });
  });

  it("con un JSON inválido no toca nada", () => {
    expect(Object.values(aplicar("not-valid-json{{")).flat()).toEqual([]);
  });
});
