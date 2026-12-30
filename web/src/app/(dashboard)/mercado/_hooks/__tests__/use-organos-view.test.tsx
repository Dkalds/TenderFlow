import { afterEach, describe, expect, it, vi } from "vitest";
import { act, waitFor } from "@testing-library/react";

/**
 * `useOrganosView` entero, con el ámbito real de la URL: el deep-link
 * `?organo_q=`, la búsqueda en el servidor con debounce y las derivaciones,
 * que no inventan totales (ADR-014).
 */

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

import { useOrganosView } from "../use-organos-view";
import { montarConAmbito } from "./montar-con-ambito";

const MOSTOLES = "Ayuntamiento de Móstoles";
const SAS = "Servicio Andaluz de Salud";
const CONSORCI = "Consorci Sanitari";

const organo = (organo_contratacion: string, count: number, importe: number, ccaa: string) => ({
  organo_contratacion,
  count,
  importe,
  pct: count,
  ccaa,
});

const LISTA = {
  organos: [organo(MOSTOLES, 9, 100, "Madrid"), organo(SAS, 5, 900, "Andalucía"), organo(CONSORCI, 2, 0, "Cataluña")],
  total_organos: 3,
  importe_total: 5_000,
  concentracion_top10: 71.5,
  treemap_breakdown: [
    { organo: MOSTOLES, tipo_contrato: "1", importe: 60 },
    { organo: MOSTOLES, tipo_contrato: "2", importe: 40 },
    { organo: SAS, tipo_contrato: "9", importe: 900 },
  ],
};
const DETALLE = { kpis: { total_licitaciones: 1 }, top_adjudicatarios: [], estacionalidad: [], top_scored: [] };
/** El total del ámbito que el titular toma del recuento general. */
const OVERVIEW = { total_licitaciones: 1_284, importe_medio: 379_000 };

/** Monta la vista y espera a tener el ranking. */
async function montar(search = "", lista: unknown = LISTA) {
  const vista = montarConAmbito(useOrganosView, search, (ruta) => {
    if (/\/analytics\/organos\/[^?]/.test(ruta)) return DETALLE;
    return ruta.includes("/analytics/overview") ? OVERVIEW : lista;
  });
  await waitFor(() => expect(vista.result.current.data).toBeDefined());
  const filtrados = () => vista.result.current.filteredItems.map((i) => i.organo_contratacion);
  return { ...vista, filtrados };
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("useOrganosView", () => {
  it("el ranking se pide con el ámbito de la URL de la página", async () => {
    const { urls } = await montar("?tecnologia=SAP&estado=PUB,EV");
    const { searchParams } = urls().find((u) => u.pathname === "/api/v1/analytics/organos")!;
    expect(searchParams.get("tecnologia")).toBe("SAP");
    expect(searchParams.get("estado")).toBe("PUB,EV");
    expect(searchParams.has("organo_q")).toBe(false);
  });

  it("el deep-link `?organo_q=` siembra la búsqueda y viaja al servidor", async () => {
    const { result, urls } = await montar("?organo_q=Móstoles");
    expect(result.current.filter).toBe("Móstoles");
    await waitFor(() => expect(urls().some((u) => u.searchParams.get("organo_q") === "Móstoles")).toBe(true));
  });

  it("la búsqueda escrita espera al debounce antes de pedir", async () => {
    const { result, urls, filtrados } = await montar();
    const pedida = () => urls().some((u) => u.searchParams.get("organo_q") === "salud");

    act(() => result.current.setFilter("salud"));
    // El filtro local se aplica al instante sobre lo que ya hay…
    expect(filtrados()).toEqual([SAS]);
    // …y la petición al servidor llega después del debounce.
    expect(pedida()).toBe(false);
    await waitFor(() => expect(pedida()).toBe(true));
  });

  it("filtra sin acentos ni mayúsculas, también por CCAA", async () => {
    const { result, filtrados } = await montar();
    act(() => result.current.setFilter("mostoles"));
    expect(filtrados()).toEqual([MOSTOLES]);
    act(() => result.current.setFilter("CATALUÑA"));
    expect(filtrados()).toEqual([CONSORCI]);
  });

  it("el perfil arranca con el primero del ranking; abrir otro pide su detalle con el nombre codificado y el ámbito", async () => {
    const { result, urls } = await montar("?tecnologia=SAP");

    // Sin nada elegido, el perfil es el del órgano con más licitaciones.
    expect(result.current.organoAbierto).toBe(MOSTOLES);
    expect(result.current.rangoAbierto).toBe(1);
    await waitFor(() => expect(result.current.detailData).toEqual(DETALLE));

    act(() => result.current.abrirOrgano(SAS));
    const detalle = () => urls().find((u) => decodeURIComponent(u.pathname) === `/api/v1/analytics/organos/${SAS}`);
    await waitFor(() => expect(detalle()).toBeDefined());
    expect(detalle()!.searchParams.get("tecnologia")).toBe("SAP");
    expect(result.current.rangoAbierto).toBe(2);

    // Cerrar el perfil no vuelve a abrir el primero.
    act(() => result.current.cerrarPerfil());
    expect(result.current.organoAbierto).toBeNull();
  });

  it("los totales son de la API, no sumas del top", async () => {
    const { result } = await montar();
    expect(result.current).toMatchObject({
      importeTotal: 5_000,
      totalOrganos: 3,
      concentracionTop10: 71.5,
      // Por licitaciones, la concentración es la cifra de la API sobre todo el ámbito.
      concentracion: { pct: 71.5, parcial: false },
      totalLicitaciones: 1_284,
    });
  });

  it("sin totales de la API quedan en null, y sin órganos no hay perfil que abrir", async () => {
    const { result } = await montar("", { organos: [], total_organos: 0 });
    expect(result.current).toMatchObject({
      importeTotal: null,
      concentracionTop10: null,
      concentracion: { pct: null, parcial: false },
      organoAbierto: null,
    });
  });

  it("por importe, la concentración se calcula sobre la lista recibida y se declara parcial", async () => {
    const { result } = await montar();
    act(() => result.current.setMetrica("importe"));
    // (100 + 900 + 0) sobre los 5.000 de importe total del ámbito.
    expect(result.current.concentracion).toEqual({ pct: 20, parcial: true });
    // El ranking y el perfil siguen a la medida: el primero pasa a ser el de más importe.
    expect(result.current.mariposa.map((f) => f.organo)).toEqual([SAS, MOSTOLES, CONSORCI]);
    expect(result.current.organoAbierto).toBe(SAS);
  });

  it("la mariposa escala cada ala a su máximo; el mapa trae medianas, etiquetas y el seleccionado", async () => {
    const { result } = await montar();

    const { mariposa, puntos, medianas } = result.current;
    expect(mariposa.map((f) => [f.organo, Math.round(f.pctCount), Math.round(f.pctImporte)])).toEqual([
      [MOSTOLES, 100, 11],
      [SAS, 56, 100],
      [CONSORCI, 22, 0],
    ]);
    expect(mariposa[0].seleccionado).toBe(true);

    expect(medianas).toEqual({ count: 5, importe: 100 });
    expect(puntos.find((p) => p.organo === MOSTOLES)).toMatchObject({ medio: 100 / 9, seleccionado: true });
    // Con tres órganos, los tres destacan y llevan nombre; y el tamaño no
    // inventa un importe medio donde no hay licitaciones.
    expect(puntos.every((p) => p.etiqueta !== "")).toBe(true);
    expect(puntos.find((p) => p.organo === CONSORCI)?.medio).toBe(0);
  });
});
