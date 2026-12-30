import { describe, it, expect, vi, afterEach } from "vitest";
import { act, renderHook, waitFor } from "@testing-library/react";
import * as React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { SessionProvider, useSession } from "@/lib/auth";
import { respuestaDeContrato } from "@/test/contrato";
import { respuesta } from "@/test/respuesta-api";

const YO = respuestaDeContrato("/api/v1/auth/me");

/** Monta la sesión con lo que `/auth/me` responde en cada llamada (la última se repite). */
function sesion(respuestas: Array<() => Response>, retry: false | number = false) {
  const fetchMock = vi.fn(async () => (respuestas.length > 1 ? respuestas.shift()! : respuestas[0])());
  vi.stubGlobal("fetch", fetchMock);
  const client = new QueryClient({ defaultOptions: { queries: { retry, retryDelay: 0 } } });
  const { result } = renderHook(() => useSession(), {
    wrapper: ({ children }: { children: React.ReactNode }) => (
      <QueryClientProvider client={client}>
        <SessionProvider>{children}</SessionProvider>
      </QueryClientProvider>
    ),
  });
  return { result, fetchMock };
}

const admin = { ...YO, email: "admin@test.com", is_admin: true };
const anonimo = { isAuthenticated: false, user: null };

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("useSession", () => {
  it("fuera de SessionProvider lanza", () => {
    expect(() => renderHook(() => useSession())).toThrow("useSession must be used within a SessionProvider");
  });

  it.each([
    ["un administrador", () => respuesta(200, admin), { isAuthenticated: true, isAdmin: true, user: admin }],
    ["quien no lo es", () => respuesta(200, { ...YO, is_admin: false }), { isAuthenticated: true, isAdmin: false }],
    ["401: sin sesión, sin error", () => respuesta(401, {}), { ...anonimo, error: null }],
    ["403: sin sesión, sin error", () => respuesta(403, {}), { ...anonimo, error: null }],
    ["5xx: error, no usuario anónimo", () => respuesta(503, {}), { ...anonimo, error: expect.any(Error) }],
    [
      "fallo de red: error, no sesión cerrada",
      () => {
        throw new TypeError("Failed to fetch");
      },
      { ...anonimo, error: expect.any(Error) },
    ],
  ])("%s", async (_caso, responder, esperado) => {
    const { result } = sesion([responder]);
    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(result.current).toMatchObject(esperado);
  });

  it("reintenta con la política del QueryClient y recupera la sesión tras un 5xx", async () => {
    const { result, fetchMock } = sesion([() => respuesta(503, {}), () => respuesta(200, YO)], 1);
    await waitFor(() => expect(result.current.isAuthenticated).toBe(true));
    expect(result.current.user?.user_id).toBe(1);
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("`refresh` vuelve a pedir la sesión", async () => {
    const { result } = sesion([() => respuesta(401, {}), () => respuesta(200, YO)]);
    await waitFor(() => expect(result.current.isLoading).toBe(false));
    await act(() => result.current.refresh());
    await waitFor(() => expect(result.current.isAuthenticated).toBe(true));
  });
});
