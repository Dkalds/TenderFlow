/**
 * Paridad del prefetch de Detalle con los hooks de la pantalla: misma clave y
 * misma ruta. Si divergen, el servidor paga la petición y el navegador la repite.
 */
import * as React from "react";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderHook, waitFor } from "@testing-library/react";
import { parseAsString, useQueryState } from "nuqs";
import { withNuqsTestingAdapter } from "nuqs/adapters/testing";
import { callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";
import { conProveedores } from "@/test/proveedores";
import { crearQueryClientDePrueba } from "@/test/query-client";

vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams() }));
vi.mock("@/hooks/use-organization", () => ({ useActiveOrganizationId: () => 7 }));

import { useFilters } from "@/lib/filters";
import { useDetalleQueries } from "../../_hooks/use-detalle-queries";
import { useDetalleTableState } from "../../_hooks/use-detalle-table";
import { useFiltrosDelListado } from "../../_hooks/use-filtros-listado";
import { PARAMETRO_FICHA, consultasDetalle } from "../prefetch";

afterEach(() => vi.unstubAllGlobals());

/** Los mismos hooks que `DetalleView` y en el mismo orden; el segundo test fija que siga siendo así. */
function useListadoDeLaPantalla() {
  const { queryFilters } = useFiltrosDelListado();
  const { q } = useFilters();
  const tabla = useDetalleTableState({ filterParams: queryFilters, q });
  const [detailId] = useQueryState(PARAMETRO_FICHA, parseAsString);
  return useDetalleQueries({ queryParams: tabla.queryParams, detailId });
}

describe("prefetch de Detalle", () => {
  it.each([
    ["", 1],
    ["?tecnologia=SAP&ccaa=MD&cierre_hasta=2026-08-27", 1],
    // Una ventana ilegible no entra en la query, ni en el hook ni en servidor.
    ["?q=erp&solo_abiertas=true&cierre_desde=27/08/2026&importe_min=1000", 1],
    ["?estado=PUB,EV&lic=2026%2F0410&ficha=completa", 2],
  ])("la clave y la ruta coinciden con las de los hooks para %j", async (search, cuantas) => {
    // Sin filas, para que no salga también el scoring de la página.
    const fetchMock = vi.fn().mockImplementation(async () => jsonResponse({ items: [], total: 0, next_cursor: null }));
    vi.stubGlobal("fetch", fetchMock);
    const client = crearQueryClientDePrueba();
    const Nuqs = withNuqsTestingAdapter({ searchParams: search });
    const Proveedores = conProveedores(client);

    const consultas = consultasDetalle(Object.fromEntries(new URLSearchParams(search)));
    expect(consultas).toHaveLength(cuantas);
    renderHook(() => useListadoDeLaPantalla(), {
      wrapper: ({ children }: { children: React.ReactNode }) => (
        <Nuqs>
          <Proveedores>{children}</Proveedores>
        </Nuqs>
      ),
    });
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(cuantas));

    const pedidas = fetchMock.mock.calls.map((call) => callUrl(call));
    for (const consulta of consultas) {
      expect(client.getQueryState(consulta.queryKey)).toBeDefined();
      expect(pedidas).toContain(consulta.path);
    }
  });

  it("la vista compone los hooks igual que este test", () => {
    const ruta = join(__dirname, "..", "..", "_components", "detalle-view.tsx");
    const vista = readFileSync(ruta, "utf8").replace(/\s+/g, " ");
    expect(vista).toContain("const { cierre, etiqueta, queryFilters } = useFiltrosDelListado();");
    expect(vista).toContain("useDetalleTableState({ filterParams: queryFilters, q })");
    expect(vista).toContain("useQueryState( PARAMETRO_FICHA,");
    expect(vista).toContain("queryParams: tabla.queryParams, detailId,");
  });
});
