import { describe, it, expect, vi } from "vitest";
import { snapshotFilters, applySnapshot } from "@/lib/saved-views";
import type { FilterValues, FiltersState } from "@/lib/filters";

const baseValues: FilterValues = {
  q: "",
  rango: { desde: null, hasta: null },
  estados: [],
  ccaas: [],
  tecnologias: [],
  importeMin: null,
  soloAbiertas: false,
};

function makeFilters(overrides: Partial<FilterValues> = {}): FilterValues {
  return { ...baseValues, ...overrides };
}

describe("applySnapshot", () => {
  function makeMockState(): FiltersState {
    return { ...baseValues, ...mockSetters() };
  }

  it("un ámbito guardado vuelve entero, cada campo a su setter", () => {
    const ambito = {
      q: "SAP",
      rango: { desde: "2024-01-01", hasta: "2024-06-30" },
      estados: ["ADJ", "PUB"],
      ccaas: ["MD", "CT"],
      tecnologias: ["IA"],
      importeMin: 50_000,
      soloAbiertas: true,
      procedimientos: ["1"],
      provincias: ["Sevilla"],
      importeMax: 900_000,
    };
    const json = snapshotFilters(ambito);
    // Los nombres también cuentan: las vistas ya guardadas se leen por ellos.
    expect(JSON.parse(json)).toEqual(ambito);

    const filters = makeMockState();
    applySnapshot(filters, json);

    expect(filters.setQ).toHaveBeenCalledWith(ambito.q);
    expect(filters.setRango).toHaveBeenCalledWith(ambito.rango);
    expect(filters.setEstados).toHaveBeenCalledWith(ambito.estados);
    expect(filters.setCcaas).toHaveBeenCalledWith(ambito.ccaas);
    expect(filters.setTecnologias).toHaveBeenCalledWith(ambito.tecnologias);
    expect(filters.setImporteMin).toHaveBeenCalledWith(ambito.importeMin);
    expect(filters.setSoloAbiertas).toHaveBeenCalledWith(ambito.soloAbiertas);
    expect(filters.setProcedimientos).toHaveBeenCalledWith(ambito.procedimientos);
    expect(filters.setProvincias).toHaveBeenCalledWith(ambito.provincias);
    expect(filters.setImporteMax).toHaveBeenCalledWith(ambito.importeMax);
  });

  it("uses defaults for missing fields in snapshot", () => {
    const filters = makeMockState();
    applySnapshot(filters, JSON.stringify({}));
    expect(filters.setQ).toHaveBeenCalledWith("");
    expect(filters.setRango).toHaveBeenCalledWith({ desde: null, hasta: null });
    expect(filters.setEstados).toHaveBeenCalledWith([]);
    expect(filters.setCcaas).toHaveBeenCalledWith([]);
    expect(filters.setTecnologias).toHaveBeenCalledWith([]);
    expect(filters.setImporteMin).toHaveBeenCalledWith(null);
  });

  it("does nothing when snapshot JSON is invalid", () => {
    const filters = makeMockState();
    applySnapshot(filters, "not-valid-json{{");
    expect(filters.setQ).not.toHaveBeenCalled();
  });
});

describe("saved views · soloAbiertas", () => {
  /**
   * Un filtro que no vuelve al restaurar la vista es peor que no tenerlo: el
   * usuario guarda "mis abiertas de Madrid", la aplica, y le salen también las
   * adjudicadas sin que nada lo indique.
   */
  it("va en la instantánea", () => {
    const snap = snapshotFilters(makeFilters({ soloAbiertas: true }));
    expect(JSON.parse(snap).soloAbiertas).toBe(true);
  });

  it("se restaura al aplicar la vista", () => {
    const filters = { ...baseValues, ...mockSetters() } as FiltersState;
    applySnapshot(filters, JSON.stringify({ soloAbiertas: true }));
    expect(filters.setSoloAbiertas).toHaveBeenCalledWith(true);
  });

  it("una vista guardada antes de que el filtro existiera lo apaga", () => {
    const filters = { ...baseValues, soloAbiertas: true, ...mockSetters() } as FiltersState;
    applySnapshot(filters, JSON.stringify({ q: "sap" }));
    expect(filters.setSoloAbiertas).toHaveBeenCalledWith(false);
  });
});

function mockSetters() {
  return {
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
    resetFilters: vi.fn(),
    procedimientos: [],
    provincias: [],
    importeMax: null,
  };
}

describe("saved views · filtros del listado (F1.1)", () => {
  it("van en la instantánea sólo si están puestos", () => {
    expect(JSON.parse(snapshotFilters(makeFilters({}))).procedimientos).toBeUndefined();
    const snap = JSON.parse(
      snapshotFilters(makeFilters({ procedimientos: ["1"], provincias: ["Madrid"], importeMax: 5e5 })),
    );
    expect(snap).toMatchObject({ procedimientos: ["1"], provincias: ["Madrid"], importeMax: 5e5 });
  });

  it("se restauran, y una vista sin ellos los apaga", () => {
    const filters = { ...baseValues, ...mockSetters() } as FiltersState;
    applySnapshot(filters, JSON.stringify({ procedimientos: ["9"], importeMax: 100 }));
    expect(filters.setProcedimientos).toHaveBeenCalledWith(["9"]);
    expect(filters.setImporteMax).toHaveBeenCalledWith(100);
    expect(filters.setProvincias).toHaveBeenCalledWith([]);
  });
});
