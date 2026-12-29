/** Las acciones de un resultado de las reglas: descartar con vuelta atrás y abrir oportunidad. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, renderHook, waitFor } from "@testing-library/react";
import { QueryClientProvider } from "@tanstack/react-query";
import { callMethod, callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";
import { crearQueryClientDePrueba } from "@/test/query-client";

const { toast, push } = vi.hoisted(() => ({
  // El fallo lo avisa el global de mutaciones, con `toast.error`.
  toast: Object.assign(vi.fn(), { error: vi.fn() }),
  push: vi.fn(),
}));
vi.mock("@/lib/toast", () => ({ toast }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));
vi.mock("@/hooks/use-organization", async (original) => ({
  ...(await original<typeof import("@/hooks/use-organization")>()),
  useActiveOrganizationId: () => 7,
}));

import { useAccionesResultado } from "../use-acciones-resultado";

const ITEM = { id_externo: "EXP-1", titulo: "Implantación" } as Parameters<
  ReturnType<typeof useAccionesResultado>["descartar"]
>[0];

const fetchMock = vi.fn();
const pedidas = () => fetchMock.mock.calls.map((c) => `${callMethod(c)} ${callUrl(c)}`);

beforeEach(() => {
  vi.clearAllMocks();
  vi.stubGlobal("fetch", fetchMock);
  fetchMock.mockImplementation((...call: unknown[]) =>
    Promise.resolve(
      jsonResponse(callUrl(call).includes("/pursuits") ? { id: 5, organization_id: 7 } : { ids: ["EXP-1"] }),
    ),
  );
});
afterEach(() => vi.unstubAllGlobals());

function montar() {
  const client = crearQueryClientDePrueba();
  return renderHook(() => useAccionesResultado(), {
    wrapper: ({ children }: { children: React.ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    ),
  });
}

describe("useAccionesResultado", () => {
  it("ofrece «Deshacer» aunque descartar el último resultado desmonte la lista", async () => {
    const { result, unmount } = montar();
    act(() => void result.current.descartar(ITEM));
    unmount();

    await waitFor(() => expect(toast).toHaveBeenCalledTimes(1));
    const { action } = toast.mock.calls[0][1] as { action: { label: string; onClick: () => void } };
    expect(action.label).toBe("Deshacer");

    action.onClick();
    await waitFor(() => expect(pedidas()).toContain("DELETE /api/v1/radar/dismissals/EXP-1?organization_id=7"));
  });

  it("si el descarte falla no dice que se descartó", async () => {
    fetchMock.mockResolvedValue(jsonResponse({ detail: "no" }, 500));
    const { result } = montar();
    await act(async () => void (await result.current.descartar(ITEM)));
    expect(toast).not.toHaveBeenCalled();
    expect(toast.error).toHaveBeenCalledTimes(1);
  });

  it("abrir crea la oportunidad y lleva a ella", async () => {
    const { result } = montar();
    act(() => result.current.abrir(ITEM));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/oportunidades/5"));
  });
});
