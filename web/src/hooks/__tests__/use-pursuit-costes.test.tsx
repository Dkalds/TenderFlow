import { act, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { useGuardarCostes, usePursuitCostes } from "@/hooks/use-pursuit-costes";
import { pursuitKeys } from "@/lib/query-keys";
import { respuestaDeContrato } from "@/test/contrato";
import { elegirOrganizacion, invalidadasPor, limpiar, montar, org, pedidas, servir } from "./entorno";
import { jsonResponse } from "./fetch-call";

const COSTE = respuestaDeContrato("/api/v1/pursuits/{pursuit_id}/costes");
const RUTA = "/api/v1/pursuits/4/costes?organization_id=1";

async function montarCoste(guardado: Response) {
  const fetchMock = servir((_url, metodo) => (metodo === "PUT" ? guardado : COSTE), [org(1)]);
  const montado = montar(() => ({ coste: usePursuitCostes(4), guardar: useGuardarCostes(4) }));
  await waitFor(() => expect(montado.result.current.coste.data?.version).toBe(3));
  const guardar = () => act(() => montado.result.current.guardar.mutateAsync({ expected_version: 3, lineas: [] }));
  return { ...montado, fetchMock, guardar };
}

beforeEach(() => elegirOrganizacion(1));
afterEach(limpiar);

describe("coste de la oferta", () => {
  it("lee y guarda en la organización activa, y refresca la oportunidad (cambia su versión)", async () => {
    const { client, fetchMock, guardar } = await montarCoste(jsonResponse({ ...COSTE, version: 4 }));

    const detalle = pursuitKeys.detail("4");
    expect(await invalidadasPor(client, [detalle], guardar)).toEqual([detalle]);
    expect(pedidas(fetchMock, "/costes").slice(0, 2)).toEqual([`GET ${RUTA}`, `PUT ${RUTA}`]);
  });

  it("con un conflicto vuelve a leer lo que hay", async () => {
    const { fetchMock, guardar } = await montarCoste(jsonResponse({ detail: "conflicto" }, 409));

    await expect(guardar).rejects.toThrow("conflicto");

    await waitFor(() => expect(pedidas(fetchMock, "/costes")).toEqual([`GET ${RUTA}`, `PUT ${RUTA}`, `GET ${RUTA}`]));
  });
});
