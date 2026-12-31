/**
 * Paridad del prefetch de Detalle con los hooks de la pantalla: misma clave y
 * misma ruta. Si divergen, el servidor paga la petición y el navegador la repite.
 */
import { describe, expect, it, vi } from "vitest";
import { renderHook, waitFor } from "@testing-library/react";
import { parseAsString, useQueryState } from "nuqs";
import { conAmbito } from "@/test/con-ambito";
import { crearQueryClientDePrueba } from "@/test/query-client";
import { apiResponde, callUrl } from "@/test/respuesta-api";

vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams() }));
vi.mock("@/hooks/use-organization", () => ({ useActiveOrganizationId: () => 7 }));

import { useFilters } from "@/lib/filters";
import { useDetalleQueries } from "../../_hooks/use-detalle-queries";
import { useDetalleTableState } from "../../_hooks/use-detalle-table";
import { useFichaAbierta } from "../../_hooks/use-ficha-abierta";
import { useFiltrosDelListado } from "../../_hooks/use-filtros-listado";
import { PARAMETRO_FICHA, consultasDetalle } from "../prefetch";

/** Los mismos hooks que `DetalleHistorico`; que la vista los compone así lo fija `detalle-historico.test.tsx`. */
function useListadoDeLaPantalla() {
  const { queryFilters } = useFiltrosDelListado();
  const { q } = useFilters();
  const tabla = useDetalleTableState({ filterParams: queryFilters, q });
  const [detailId] = useQueryState(PARAMETRO_FICHA, parseAsString);
  useFichaAbierta(detailId, { errorEnLinea: true, esperar: true });
  return useDetalleQueries({ queryParams: tabla.queryParams });
}

describe("prefetch de Detalle", () => {
  it("de lo que está en plazo solo adelanta la ficha: su Score depende de la organización", () => {
    expect(consultasDetalle({ tecnologia: "SAP" })).toEqual([]);
    expect(consultasDetalle({ lic: "2026/0410" }).map((consulta) => consulta.path)).toEqual([
      "/api/v1/licitaciones/2026%2F0410",
    ]);
  });

  it.each([
    ["?historico=1", 1],
    // Un cierre que ya pasó solo existe en el histórico: no hace falta decirlo.
    ["?tecnologia=SAP&ccaa=MD&cierre_hasta=2026-08-27", 1],
    // Una ventana ilegible no entra en la query, ni en el hook ni en servidor.
    ["?historico=1&q=erp&solo_abiertas=true&cierre_desde=27/08/2026&importe_min=1000", 1],
    ["?historico=1&estado=PUB,EV&lic=2026%2F0410&ficha=completa", 2],
  ])("la clave y la ruta coinciden con las de los hooks para %j", async (search, cuantas) => {
    // Sin filas, para que no salga también el scoring de la página.
    const fetchMock = apiResponde(200, { items: [], total: 0, next_cursor: null });
    const client = crearQueryClientDePrueba();

    const consultas = consultasDetalle(Object.fromEntries(new URLSearchParams(search)));
    expect(consultas).toHaveLength(cuantas);
    renderHook(() => useListadoDeLaPantalla(), { wrapper: conAmbito(search, client) });
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(cuantas));

    const pedidas = fetchMock.mock.calls.map((call) => callUrl(call));
    for (const consulta of consultas) {
      expect(client.getQueryState(consulta.queryKey)).toBeDefined();
      expect(pedidas).toContain(consulta.path);
    }
  });
});
