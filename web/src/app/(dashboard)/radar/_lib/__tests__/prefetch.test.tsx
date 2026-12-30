import { afterEach, expect, it, vi } from "vitest";
import { renderHook, waitFor } from "@testing-library/react";
import { callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";
import { useRadarDismissals } from "@/hooks/use-radar";
import { conProveedores } from "@/test/proveedores";
import { crearQueryClientDePrueba } from "@/test/query-client";
import { useRadarProximas } from "../../_hooks/use-radar-proximas";
import { consultasRadar } from "../prefetch";

vi.mock("@/hooks/use-organization", () => ({
  useActiveOrganizationId: () => 8,
  organizacionResuelta: () => true,
}));

afterEach(() => vi.unstubAllGlobals());

const CUERPOS: Record<string, unknown> = {
  "/api/v1/radar/dismissals": { ids: ["A-1", "B-2"] },
  "/api/v1/radar/proximas": { items: [], total: 0, con_fecha_prevista: 0, estados: ["PRE", "CPM"] },
};
const cuerpoDe = (url: string) => CUERPOS[url.split("?")[0]];

// Si divergen, el cliente repite la petición o el hook lee una forma que no espera.
it("el prefetch del Radar cachea bajo la clave de sus hooks, pide la misma ruta y guarda la misma forma", async () => {
  const fetchMock = vi.fn(async (...call: unknown[]) => jsonResponse(cuerpoDe(callUrl(call))));
  vi.stubGlobal("fetch", fetchMock);
  const client = crearQueryClientDePrueba();

  renderHook(() => [useRadarDismissals(), useRadarProximas()], { wrapper: conProveedores(client) });
  await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
  await waitFor(() => expect(client.isFetching()).toBe(0));

  const pedidas = fetchMock.mock.calls.map((call) => callUrl(call));
  expect(pedidas).toContain("/api/v1/radar/dismissals?organization_id=8");
  expect(consultasRadar().some((c) => c.path.includes("dismissals"))).toBe(false);
  for (const consulta of consultasRadar()) {
    expect(pedidas).toContain(consulta.path);
    const cuerpo = cuerpoDe(consulta.path);
    const esperado = consulta.transformar ? consulta.transformar(cuerpo) : cuerpo;
    expect(client.getQueryData(consulta.queryKey)).toEqual(esperado);
  }
});
