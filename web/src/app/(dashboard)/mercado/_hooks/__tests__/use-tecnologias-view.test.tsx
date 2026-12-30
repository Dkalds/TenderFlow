import { afterEach, describe, expect, it, vi } from "vitest";
import { act, waitFor } from "@testing-library/react";
import { filteredQueryKey } from "@/lib/filtered-query";
import { respuestaDeContrato } from "@/test/contrato";

/**
 * `useTecnologiasView` con el ámbito real de la URL, y las transformaciones de
 * la vista: todas pivotan u ordenan lo que el backend ya calculó (ADR-014); el
 * único agregado local es el bucket «Otros» del donut.
 */

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

import { useTecnologiasView } from "../use-tecnologias-view";
import { montarConAmbito } from "./montar-con-ambito";

const tech = (tecnologia: string, count: number, importe: number) => ({
  tecnologia,
  count,
  importe,
  importe_medio: importe / Math.max(count, 1),
  pct: count,
  pct_adjudicado: 50,
});

const AGREGADO = {
  tecnologias: [
    tech("SAP", 40, 4_000_000),
    tech("Oracle", 30, 0),
    ...Array.from({ length: 10 }, (_, i) => tech(`T${i}`, 10 - i, 1_000 * (i + 1))),
  ],
  sin_clasificar: 5,
  n_tecnologias: 12,
  tecnologia_lider: "SAP",
  lider_count: 40,
  importe_medio_global: 1,
  tasa_adjudicacion_media: 50,
  cross_organo: [
    { organo: "Org A", tecnologia: "SAP", count: 5 },
    { organo: "Org B", tecnologia: "SAP", count: 2 },
    { organo: "Org B", tecnologia: "Oracle", count: 9 },
  ],
  cross_geo: [
    { ccaa: "Madrid", tecnologia: "SAP", count: 3 },
    { ccaa: "Cataluña", tecnologia: "SAP", count: 1 },
    { ccaa: "Cataluña", tecnologia: "Oracle", count: 6 },
  ],
  evolucion_mensual: [
    { mes: "2026-02", tecnologia: "SAP", count: 2, importe: 200 },
    { mes: "2026-01", tecnologia: "SAP", count: 1, importe: 100 },
    { mes: "2026-01", tecnologia: "Oracle", count: 4, importe: 50 },
  ],
};
const DETALLE = { tecnologia: "SAP", n: 1, importe_total: 10, importe_medio: 10, items: [] };
const SCORING = respuestaDeContrato("/api/v1/analytics/scoring");

const RUTA_AGREGADO = "/api/v1/analytics/tecnologias";
const RUTA_DETALLE = "/api/v1/analytics/tecnologias/detail";
const RUTA_SCORING = "/api/v1/analytics/scoring";

/** Monta la vista y espera al agregado. `pedida` es la petición a una ruta exacta. */
async function montar(search = "", agregado: unknown = AGREGADO) {
  const vista = montarConAmbito(useTecnologiasView, search, (ruta) => {
    if (ruta.startsWith(RUTA_DETALLE)) return DETALLE;
    return ruta.startsWith(RUTA_SCORING) ? SCORING : agregado;
  });
  await waitFor(() => expect(vista.result.current.data).toBeDefined());
  return { ...vista, pedida: (ruta: string) => vista.urls().find((u) => u.pathname === ruta) };
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("useTecnologiasView", () => {
  it("el ámbito de la URL de la página viaja en las dos peticiones iniciales", async () => {
    const { pedida } = await montar("?tecnologia=SAP&ccaa=MD&solo_abiertas=true&vista=tecnologias");

    for (const ruta of [RUTA_AGREGADO, RUTA_SCORING]) {
      const params = Object.fromEntries(pedida(ruta)!.searchParams);
      expect(params).toMatchObject({ tecnologia: "SAP", ccaa: "MD", solo_abiertas: "true" });
      // `vista` es de la página, no del ámbito: no llega a la API.
      expect(params).not.toHaveProperty("vista");
    }
    expect(pedida(RUTA_SCORING)!.searchParams.get("limit")).toBe("20");
    // Sin tecnología elegida en la vista, el detalle no se pide.
    expect(pedida(RUTA_DETALLE)).toBeUndefined();
  });

  it("sin ámbito la petición sale sin query", async () => {
    const { pedida } = await montar();
    expect(pedida(RUTA_AGREGADO)!.search).toBe("");
  });

  it.each([
    ["", "SAP"],
    // El ámbito gana a los params explícitos en `mergeFilteredParams`: sin
    // cuidado, el panel de «Oracle» enseñaría el detalle de SAP.
    ["&tecnologia=SAP", "Oracle"],
  ])("con «?ccaa=MD%s», el detalle pide la tecnología elegida en la vista (%s)", async (filtro, elegida) => {
    const { result, pedida, client } = await montar(`?ccaa=MD${filtro}`);

    act(() => result.current.setSelectedTech(elegida));
    await waitFor(() => expect(result.current.detalle).toEqual(DETALLE));

    const params = pedida(RUTA_DETALLE)!.searchParams;
    expect(params.get("tecnologia")).toBe(elegida);
    // El resto del ámbito sigue aplicando al detalle, y el agregado conserva el suyo.
    expect(params.get("ccaa")).toBe("MD");
    expect(pedida(RUTA_AGREGADO)!.search).toContain(filtro);

    // Una clave con la tecnología de la URL colisionaría con su detalle.
    const clave = filteredQueryKey(["analytics", "tecnologias", "detail", elegida], RUTA_DETALLE, {
      tecnologia: elegida,
      ccaa: "MD",
    });
    expect(client.getQueryData(clave)).toEqual(DETALLE);
  });

  it("el donut agrupa en «Otros» lo que pasa de diez y conserva los totales", async () => {
    const { donutData } = (await montar()).result.current;
    expect(donutData).toHaveLength(10);
    expect(donutData.slice(0, 2).map((d) => d.tecnologia)).toEqual(["SAP", "Oracle"]);
    expect(donutData[9].tecnologia).toBe("Otros");
    const suma = (xs: { count: number }[]) => xs.reduce((s, x) => s + x.count, 0);
    expect(suma(donutData)).toBe(suma(AGREGADO.tecnologias));
  });

  it("las barras recortan a quince, excluyen importe cero y van en orden ascendente para el eje", async () => {
    const { volumeBar, importeBar } = (await montar()).result.current;
    expect(volumeBar.length).toBeLessThanOrEqual(15);
    expect(volumeBar.at(-1)?.tecnologia).toBe("SAP");
    expect(importeBar.some((b) => b.tecnologia === "Oracle")).toBe(false);
    expect(importeBar.at(-1)?.tecnologia).toBe("SAP");
    expect(volumeBar.every((b) => b._color.startsWith("hsl("))).toBe(true);
  });

  it("la métrica de la evolución y el filtro local no vuelven a pedir nada", async () => {
    const { result, urls } = await montar();
    const pedidas = urls().length;

    expect(result.current.evolTechs).toEqual(["Oracle", "SAP"]);
    expect(result.current.evolData).toEqual([
      { mes: "2026-01", SAP: 1, Oracle: 4 },
      { mes: "2026-02", SAP: 2 },
    ]);
    act(() => result.current.setTrendMetric("importe"));
    expect(result.current.evolData[0]).toEqual({ mes: "2026-01", SAP: 100, Oracle: 50 });

    // Por subcadena y sin mayúsculas.
    act(() => result.current.setFilter("orac"));
    expect(result.current.filteredItems.map((i) => i.tecnologia)).toEqual(["Oracle"]);
    expect(result.current.scoredItems).toEqual(SCORING.opportunities);
    expect(urls()).toHaveLength(pedidas);
  });

  it("el heatmap y el reparto geográfico ordenan por totales del backend", async () => {
    const { heatmap, geoTechs, geoData } = (await montar()).result.current;
    expect(heatmap).toMatchObject({ techs: ["Oracle", "SAP"], organos: ["Org B", "Org A"], maxVal: 9 });
    expect(heatmap!.cell.get("SAP||Org A")).toBe(5);
    expect(geoTechs).toEqual(["Oracle", "SAP"]);
    expect(geoData.map((g) => g.ccaa)).toEqual(["Cataluña", "Madrid"]);
  });

  it("sin cruces no hay heatmap: no se fabrica una matriz vacía", async () => {
    const { result } = await montar("", { ...AGREGADO, cross_organo: [], tecnologias: [] });
    expect(result.current.heatmap).toBeNull();
    expect(result.current.donutData).toEqual([]);
  });
});
