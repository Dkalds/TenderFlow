/**
 * Paridad del prefetch de la ficha de la oportunidad con su hook: misma clave,
 * misma ruta y misma forma (el `select` del hook no toca la caché).
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderHook, waitFor } from "@testing-library/react";
import { callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";
import { useOrganizations } from "@/hooks/use-organization";
import { conProveedores } from "@/test/proveedores";
import { crearQueryClientDePrueba } from "@/test/query-client";
import { consultasFicha } from "../prefetch";

afterEach(() => vi.unstubAllGlobals());

describe("prefetch de la ficha de la oportunidad", () => {
  it("cachea bajo la clave del hook, pide la misma ruta y guarda la misma forma", async () => {
    const organizaciones = [
      { id: 1, name: "Personal", role: "owner", is_personal: true },
      { id: 21, name: "Equipo SAP", role: "admin", is_personal: false },
    ];
    const fetchMock = vi.fn().mockImplementation(async () => jsonResponse(organizaciones));
    vi.stubGlobal("fetch", fetchMock);
    const client = crearQueryClientDePrueba();

    renderHook(() => useOrganizations(), { wrapper: conProveedores(client) });
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    await waitFor(() => expect(client.isFetching()).toBe(0));

    // Una sola consulta, y ni en la ruta ni en la clave hay organización activa:
    // el servidor no la conoce (regla 2 de `lib/server-prefetch.ts`).
    expect(consultasFicha()).toEqual([{ queryKey: ["organizations"], path: "/api/v1/organizations" }]);
    const [consulta] = consultasFicha();
    expect(fetchMock.mock.calls.map(callUrl)).toContain(consulta.path);
    expect(client.getQueryData(consulta.queryKey)).toEqual(organizaciones);
  });
});
