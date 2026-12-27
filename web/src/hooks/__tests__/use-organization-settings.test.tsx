/**
 * Guardar un ajuste de la organización no puede pisar los de otro
 * administrador: la caché de esta pestaña puede llevar un rato atrasada.
 */
import type { ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useUpdateOrganizationSettings } from "@/hooks/use-organization-settings";
import { organizationKeys } from "@/lib/query-keys";
import { callMethod, jsonResponse } from "./fetch-call";

const EN_CACHE = { organization_id: 7, tecnologias: ["SAP"], probabilidades_etapa: { preparing: 70 } };
const EN_SERVIDOR = { ...EN_CACHE, tecnologias: ["ORACLE"], probabilidades_etapa: { preparing: 70, identified: 5 } };

const pedir = vi.fn(async (_url: RequestInfo | URL, init?: RequestInit) =>
  jsonResponse(init?.method === "PUT" ? { ...EN_SERVIDOR, ...JSON.parse(String(init.body)) } : EN_SERVIDOR),
);

function montar() {
  const client = new QueryClient();
  client.setQueryData(organizationKeys.settings(7), EN_CACHE);
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  return { client, ...renderHook(() => useUpdateOrganizationSettings(7), { wrapper }) };
}

const cuerposDePut = () =>
  pedir.mock.calls
    .filter((llamada) => callMethod(llamada) === "PUT")
    .map((llamada) => JSON.parse(String(llamada[1]?.body)));

beforeEach(() => {
  pedir.mockClear();
  vi.stubGlobal("fetch", pedir);
});
afterEach(() => vi.unstubAllGlobals());

describe("useUpdateOrganizationSettings", () => {
  it("manda solo la clave que cambia y se queda con lo que responde el servidor", async () => {
    const { client, result } = montar();
    await act(() => result.current.mutateAsync({ objetivo_anual_eur: 450000 }));

    expect(cuerposDePut()).toEqual([{ objetivo_anual_eur: 450000 }]);
    expect(client.getQueryData(organizationKeys.settings(7))).toMatchObject({
      tecnologias: ["ORACLE"],
      objetivo_anual_eur: 450000,
    });
  });

  it("lo que se compone sobre lo guardado se lee del servidor, no de la caché", async () => {
    const { result } = montar();
    await act(() =>
      result.current.mutateAsync((guardados) => ({
        probabilidades_etapa: { ...guardados.probabilidades_etapa, submitted: 60 },
      })),
    );

    expect(cuerposDePut()).toEqual([{ probabilidades_etapa: { preparing: 70, identified: 5, submitted: 60 } }]);
  });
});
