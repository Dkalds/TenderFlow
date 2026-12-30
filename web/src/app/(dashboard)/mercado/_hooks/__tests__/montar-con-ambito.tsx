import { renderHook } from "@testing-library/react";
import { conAmbito } from "@/test/con-ambito";
import { irA } from "@/test/navegacion-superficial";
import { crearQueryClientDePrueba } from "@/test/query-client";
import { callUrl, servir } from "@/test/respuesta-api";

/**
 * Monta el hook de una vista con el ámbito **real**: nuqs lee `search` y
 * `useFilteredQuery` va sin dobles. Solo se dobla `fetch`, con lo que `cuerpo`
 * diga para cada ruta.
 */
export function montarConAmbito<T>(usar: () => T, search: string, cuerpo: (ruta: string) => unknown) {
  irA(`/mercado${search}`);
  const fetchMock = servir(cuerpo);
  const client = crearQueryClientDePrueba();
  const urls = () => fetchMock.mock.calls.map((call) => new URL(callUrl(call), "http://x"));
  return { ...renderHook(usar, { wrapper: conAmbito(search, client) }), client, urls };
}
