/**
 * El prefetch del Resumen sólo sirve si su clave y su ruta son **exactamente** las
 * que pide la pantalla en el navegador: se comprueba montando su propio hook,
 * porque al separarse dejaría de servir en silencio.
 */
import { renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { useFilteredQuery } from "@/hooks/use-filtered-query";
import { filterParamsFromSearch } from "@/lib/filter-params";
import { analyticsKeys } from "@/lib/query-keys";
import { conAmbito } from "@/test/con-ambito";
import { crearQueryClientDePrueba } from "@/test/query-client";
import { pedidas, servir } from "@/test/respuesta-api";
import { useCosta } from "../../_hooks/use-costa";
import { CIERRES, consultasResumen, ventanaDeCierres } from "../prefetch";

vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams() }));

const AMBITOS = ["", "?tecnologia=SAP&ccaa=MD", "?q=erp&solo_abiertas=true&importe_min=0"];

describe("prefetch del Resumen", () => {
  it.each([
    ["el hook con ámbito", () => useFilteredQuery([...CIERRES.baseKey], CIERRES.url, {}, ventanaDeCierres())],
    ["la pantalla", useCosta],
  ])("la clave y la ruta son las que pide %s", async (_quien, usar) => {
    for (const search of AMBITOS) {
      const fetchMock = servir(() => new Promise(() => {}));
      const client = crearQueryClientDePrueba();
      const { unmount } = renderHook(() => void usar(), { wrapper: conAmbito(search, client) });
      await waitFor(() => expect(pedidas(fetchMock, CIERRES.url)).toHaveLength(1));

      const consultas = consultasResumen(filterParamsFromSearch(new URLSearchParams(search)));
      expect(
        consultas.map(({ path }) => `GET ${path}`),
        search,
      ).toEqual(pedidas(fetchMock, CIERRES.url));
      expect(
        consultas.filter(({ queryKey }) => !client.getQueryState(queryKey)),
        search,
      ).toEqual([]);
      unmount();
    }
  });

  it("no comparte clave con el recuento de la barra", () => {
    // La barra vive en el layout y crea su consulta antes que el `HydrationBoundary` de la
    // página: con la misma clave, lo prefetcheado se hidrata en un efecto y el HTML se rehace.
    for (const search of AMBITOS) {
      const params = filterParamsFromSearch(new URLSearchParams(search));
      const claves = consultasResumen(params).map(({ queryKey }) => queryKey);
      expect(claves).not.toContainEqual(analyticsKeys.overview(params));
    }
  });

  it("pide los 30 días de la carta, contando hoy, y hoy es el de Madrid", () => {
    // En UTC es todavía 31 de diciembre.
    vi.setSystemTime(new Date("2026-12-31T23:30:00Z"));
    expect(ventanaDeCierres()).toEqual({ desde: "2027-01-01", hasta: "2027-01-30", solo_abiertas: "true" });
  });
});
