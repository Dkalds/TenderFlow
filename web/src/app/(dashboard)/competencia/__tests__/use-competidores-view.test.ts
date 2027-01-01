/**
 * El cableado de `_hooks/use-competidores-view.ts` (las reglas de cada serie van
 * en `competidores-series.test.ts` y `competidores-cruces.test.ts`): la búsqueda
 * llega al ranking, al mapa y a la matriz, pero no al titular ni al reparto.
 */
import { describe, it, expect } from "vitest";
import { renderHook } from "@testing-library/react";

import { useCompetidoresView, type CompetidoresViewInput } from "../_hooks/use-competidores-view";

import { ACME, BETA, GAMMA } from "./competidores-fixtures";

const nombres = (lista: { nombre: string }[]) => lista.map((c) => c.nombre);

function vista(cambios: Partial<CompetidoresViewInput> = {}) {
  const input: CompetidoresViewInput = {
    competitors: [ACME, BETA, GAMMA],
    heatmapCcaa: [{ empresa: "Acme Sistemas", ccaa: "Madrid", count: 4, importe: 400_000 }],
    estacionalidad: [{ mes: 3, count: 2, importe: 10 }],
    totalAdjudicaciones: 50,
    totalEmpresas: 3,
    search: "",
    sortKey: "count",
    sortDir: "desc",
    metrica: "importe",
    lente: "precio",
    seleccion: null,
    perfilCerrado: false,
    rival: null,
    vigiladas: new Set<number>(),
    ...cambios,
  };
  return renderHook(() => useCompetidoresView(input)).result.current;
}

describe("useCompetidoresView", () => {
  it("expone todas las series de la pantalla, con el perfil abierto en la primera", () => {
    const v = vista();
    expect(nombres(v.ordenados)).toEqual(["Acme Sistemas", "Beta Consulting", "Gamma Redes"]);
    expect(v.tabla.map((c) => c.count)).toEqual([10, 7, 4]);
    expect(v.concentracion.pct).toBe(64);
    // «Otras» son los 36 puntos que la API reparte entre empresas que no son estas tres.
    expect(nombres(v.reparto)).toEqual(["Acme Sistemas", "Beta Consulting", "Gamma Redes", "Otras empresas"]);
    expect(nombres(v.mapa.puntos)).toEqual(["Acme Sistemas", "Beta Consulting"]);
    expect(v.heatmap.empresas).toEqual(["Acme Sistemas"]);
    expect(v.meses).toHaveLength(12);
    expect(v.duelo).toBeNull();
    expect(v.abierta).toBe(ACME);
    expect(v.rangoAbierta).toBe(1);
  });

  it("la medida activa reordena el ranking y recalcula el titular", () => {
    // Gamma gana más veces que Beta, aunque menos dinero.
    const v = vista({ metrica: "count" });
    expect(nombres(v.ordenados)).toEqual(["Acme Sistemas", "Gamma Redes", "Beta Consulting"]);
    expect(v.concentracion.pct).toBe(42);
  });

  it("la búsqueda llega al ranking, al mapa, a la matriz y al perfil, no al titular ni al reparto", () => {
    const v = vista({ search: "beta" });
    expect(nombres(v.ordenados)).toEqual(["Beta Consulting"]);
    expect(nombres(v.tabla)).toEqual(["Beta Consulting"]);
    expect(nombres(v.mapa.puntos)).toEqual(["Beta Consulting"]);
    expect(v.heatmap.empresas).toEqual([]);
    expect(v.abierta).toBe(BETA);
    // Buscar «beta» no convierte a Beta en el 100 % del mercado.
    expect(v.concentracion.pct).toBe(64);
    expect(v.reparto[0].nombre).toBe("Acme Sistemas");
  });

  it("con rival aparece el cara a cara contra el perfil abierto, salvo que esté cerrado", () => {
    const v = vista({ seleccion: "Acme Sistemas", rival: "Gamma Redes" });
    expect(v.rival).toBe(GAMMA);
    expect(v.duelo).toHaveLength(8);

    const cerrado = vista({ perfilCerrado: true, rival: "Gamma Redes" });
    expect(cerrado.abierta).toBeNull();
    expect(cerrado.duelo).toBeNull();
  });

  it("tolera un dataset todavía sin cargar", () => {
    const v = vista({
      competitors: undefined,
      heatmapCcaa: undefined,
      estacionalidad: undefined,
      totalAdjudicaciones: null,
      totalEmpresas: null,
    });
    expect(v.ordenados).toEqual([]);
    expect(v.reparto).toEqual([]);
    expect(v.mapa.puntos).toEqual([]);
    expect(v.concentracion.pct).toBeNull();
    expect(v.abierta).toBeNull();
  });
});
