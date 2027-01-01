/** Guardar los NIF cambia cuál es tu empresa en Competencia, que lo lee de los ajustes. */
import { expect, it } from "vitest";

import { invalidadasPor, lanzar, montar, servir } from "@/hooks/__tests__/entorno";
import { organizationKeys } from "@/lib/query-keys";

import { useSaveOrganizationNifs } from "../use-organization-capacidad";

it("guardar los NIF refresca los ajustes de esa organización, y solo los suyos", async () => {
  servir(() => ({ organization_id: 7, nifs: [] }));
  const { client, result } = montar(() => useSaveOrganizationNifs(7));
  const [suyos, deOtra] = [organizationKeys.settings(7), organizationKeys.settings(8)];

  expect(await invalidadasPor(client, [suyos, deOtra], lanzar(result.current, []))).toEqual([suyos]);
});
