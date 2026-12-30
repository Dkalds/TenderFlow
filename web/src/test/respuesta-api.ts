import { type Mock, vi } from "vitest";

/** Una `Response` real y no un literal: `apiMutate` lee su cuerpo. */
export function respuesta(status: number, cuerpo: unknown): Response {
  return new Response(JSON.stringify(cuerpo), { status, headers: { "Content-Type": "application/json" } });
}

/** Dobla `fetch` con esa respuesta en cada llamada. Se retira con `vi.unstubAllGlobals()`. */
export function apiResponde(status: number, cuerpo: unknown): Mock<typeof fetch> {
  const fetchMock = vi.fn<typeof fetch>(async () => respuesta(status, cuerpo));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

/** El cuerpo JSON que llevó la petición número `n`. */
export function cuerpoEnviado(fetchMock: Mock<typeof fetch>, n = 0): unknown {
  return JSON.parse(String(fetchMock.mock.calls[n][1]?.body));
}
