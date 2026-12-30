import type { ReactNode } from "react";
import { QueryClientProvider } from "@tanstack/react-query";
import { renderHook } from "@testing-library/react";
import { withNuqsTestingAdapter } from "nuqs/adapters/testing";
import { vi } from "vitest";
import { callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";
import { irA } from "@/test/navegacion-superficial";
import { crearQueryClientDePrueba } from "@/test/query-client";

/**
 * Monta el hook de una vista con el ámbito **real**: nuqs lee `search` y
 * `useFilteredQuery` va sin dobles. Solo se dobla `fetch`, con lo que `cuerpo`
 * diga para cada ruta; se retira con `vi.unstubAllGlobals()`.
 */
export function montarConAmbito<T>(usar: () => T, search: string, cuerpo: (ruta: string) => unknown) {
  irA(`/mercado${search}`);
  const fetchMock = vi.fn(async (...call: unknown[]) => jsonResponse(cuerpo(callUrl(call))));
  vi.stubGlobal("fetch", fetchMock);
  const client = crearQueryClientDePrueba();
  const Nuqs = withNuqsTestingAdapter({ searchParams: search });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <Nuqs>
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    </Nuqs>
  );
  const urls = () => fetchMock.mock.calls.map((call) => new URL(callUrl(call), "http://x"));
  return { ...renderHook(usar, { wrapper }), client, urls };
}
