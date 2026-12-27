import * as React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import { useOrganizationStore } from "@/hooks/use-organization";
import { useGuardarCostes, usePursuitCostes } from "@/hooks/use-pursuit-costes";
import { pursuitKeys } from "@/lib/query-keys";
import { respuestaDeContrato } from "@/test/contrato";
import { callMethod, callUrl, jsonResponse } from "./fetch-call";

const COSTE = respuestaDeContrato("/api/v1/pursuits/{pursuit_id}/costes");
const ORGANIZACION = { ...respuestaDeContrato("/api/v1/organizations")[0], id: 1 };

function montar(guardado: () => Response) {
  const fetchMock = vi.fn((...call: unknown[]) => {
    if (callUrl(call).includes("/organizations")) return Promise.resolve(jsonResponse([ORGANIZACION]));
    return Promise.resolve(callMethod(call) === "PUT" ? guardado() : jsonResponse(COSTE));
  });
  vi.stubGlobal("fetch", fetchMock);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: React.ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  const { result } = renderHook(() => ({ coste: usePursuitCostes(4), guardar: useGuardarCostes(4) }), { wrapper });
  const lecturas = () =>
    fetchMock.mock.calls.filter((c) => callUrl(c).includes("/costes") && callMethod(c) !== "PUT").length;
  return { client, fetchMock, result, lecturas };
}

beforeEach(() => useOrganizationStore.setState({ activeOrganizationId: 1 }));
afterEach(() => {
  useOrganizationStore.setState({ activeOrganizationId: null });
  vi.unstubAllGlobals();
});

describe("coste de la oferta", () => {
  it("lee y guarda en la organización activa, y refresca la oportunidad (cambia su versión)", async () => {
    const { client, fetchMock, result } = montar(() => jsonResponse({ ...COSTE, version: 4 }));
    client.setQueryData(pursuitKeys.detail("4"), {});
    await waitFor(() => expect(result.current.coste.data?.version).toBe(3));

    await act(() => result.current.guardar.mutateAsync({ expected_version: 3, lineas: [] }));

    const put = fetchMock.mock.calls.find((c) => callMethod(c) === "PUT")!;
    expect(callUrl(put)).toContain("/api/v1/pursuits/4/costes?organization_id=1");
    expect(client.getQueryState(pursuitKeys.detail("4"))?.isInvalidated).toBe(true);
  });

  it("con un conflicto vuelve a leer lo que hay", async () => {
    const { result, lecturas } = montar(() => jsonResponse({ detail: "conflicto" }, 409));
    await waitFor(() => expect(result.current.coste.isSuccess).toBe(true));
    const antes = lecturas();

    await act(() => result.current.guardar.mutateAsync({ expected_version: 1, lineas: [] }).catch(() => undefined));

    await waitFor(() => expect(lecturas()).toBeGreaterThan(antes));
  });
});
