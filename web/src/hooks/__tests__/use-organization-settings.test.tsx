/**
 * Guardar un ajuste de la organización no puede pisar los de otro
 * administrador: la caché de esta pestaña puede llevar un rato atrasada.
 */
import { act } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { useUpdateOrganizationSettings } from "@/hooks/use-organization-settings";
import { organizationKeys, perfilKeys, watchlistKeys } from "@/lib/query-keys";
import { cuerpos, montar, pedidas, servir } from "./entorno";

const EN_CACHE = { organization_id: 7, tecnologias: ["SAP"], probabilidades_etapa: { preparing: 70 } };
const EN_SERVIDOR = { ...EN_CACHE, tecnologias: ["ORACLE"], probabilidades_etapa: { preparing: 70, identified: 5 } };

function montarAjustes() {
  const fetchMock = servir((_url, metodo, init) =>
    metodo === "PUT" ? { ...EN_SERVIDOR, ...JSON.parse(String(init?.body)) } : EN_SERVIDOR,
  );
  const montado = montar(() => useUpdateOrganizationSettings(7));
  montado.client.setQueryData(organizationKeys.settings(7), EN_CACHE);
  return { ...montado, fetchMock };
}

describe("useUpdateOrganizationSettings", () => {
  it("manda solo la clave que cambia y se queda con lo que responde el servidor", async () => {
    const { client, fetchMock, result } = montarAjustes();
    await act(() => result.current.mutateAsync({ objetivo_anual_eur: 450000 }));

    expect(cuerpos(fetchMock, "PUT")).toEqual([{ objetivo_anual_eur: 450000 }]);
    expect(client.getQueryData(organizationKeys.settings(7))).toMatchObject({
      tecnologias: ["ORACLE"],
      objetivo_anual_eur: 450000,
    });
  });

  it.each([
    ["la vista previa de Mi perfil, que se cuenta dentro de este ámbito", perfilKeys.preview(7, "{}")],
    ["las alertas: sin ninguna, guardar las tecnologías crea la diaria", watchlistKeys.rules],
  ])("deja vieja %s", async (_cual, clave) => {
    const { client, result } = montarAjustes();
    client.setQueryData(clave, {});
    await act(() => result.current.mutateAsync({ tecnologias: ["SAP"] }));
    expect(client.getQueryState(clave)?.isInvalidated).toBe(true);
  });

  it("lo que se compone sobre lo guardado se lee del servidor, no de la caché", async () => {
    const { fetchMock, result } = montarAjustes();
    await act(() =>
      result.current.mutateAsync((guardados) => ({
        probabilidades_etapa: { ...guardados.probabilidades_etapa, submitted: 60 },
      })),
    );

    const RUTA = "/api/v1/organizations/7/settings";
    expect(pedidas(fetchMock)).toEqual([`GET ${RUTA}`, `PUT ${RUTA}`]);
    expect(cuerpos(fetchMock, "PUT")).toEqual([
      { probabilidades_etapa: { preparing: 70, identified: 5, submitted: 60 } },
    ]);
  });
});
