/**
 * El prefetch del Resumen sólo sirve si su clave es **exactamente** la que
 * pedirán las bandas en el navegador: se comprueba contra el hook real y contra
 * lo que los componentes piden, porque al separarse dejaría de servir en silencio.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { useFilteredQuery } from "@/hooks/use-filtered-query";
import { filterParamsFromSearch } from "@/lib/filter-params";
import { analyticsKeys } from "@/lib/query-keys";
import { conAmbito } from "@/test/con-ambito";
import { crearQueryClientDePrueba } from "@/test/query-client";
import { pedidas, servir } from "@/test/respuesta-api";
import { CONSULTAS_CON_AMBITO_RESUMEN, consultasResumen } from "../prefetch";

vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams() }));

describe("prefetch del Resumen", () => {
  it.each(["", "?tecnologia=SAP&ccaa=MD", "?q=erp&solo_abiertas=true&importe_min=0"])(
    "para %j la clave y la ruta son las del hook, y ninguna la del recuento de la barra",
    async (search) => {
      const fetchMock = servir(() => ({}));
      const client = crearQueryClientDePrueba();
      renderHook(() => CONSULTAS_CON_AMBITO_RESUMEN.map(({ baseKey, url }) => useFilteredQuery([...baseKey], url)), {
        wrapper: conAmbito(search, client),
      });
      await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(CONSULTAS_CON_AMBITO_RESUMEN.length));

      const params = filterParamsFromSearch(new URLSearchParams(search));
      const consultas = consultasResumen(params);
      expect(pedidas(fetchMock).sort()).toEqual(consultas.map(({ path }) => `GET ${path}`).sort());
      const claves = consultas.map(({ queryKey }) => queryKey);
      expect(claves.filter((clave) => !client.getQueryState(clave))).toEqual([]);
      // La barra vive en el layout y crea su consulta antes que el `HydrationBoundary` de la
      // página: con la misma clave, lo prefetcheado se hidrata en un efecto y el HTML se rehace.
      expect(claves).not.toContainEqual(analyticsKeys.overview(params));
    },
  );

  it("las bandas del Resumen siguen pidiendo esas consultas", () => {
    const componentes = join(__dirname, "..", "..", "_components");
    const fuentes = ["cifras-periodo.tsx", "atencion-cards.tsx"]
      .map((f) => readFileSync(join(componentes, f), "utf8"))
      .join("\n")
      .replace(/\s+/g, " ");
    for (const { baseKey, url } of CONSULTAS_CON_AMBITO_RESUMEN) {
      expect(fuentes).toContain(`${JSON.stringify(baseKey).replace(/,/g, ", ")}, "${url}"`);
    }
  });
});
