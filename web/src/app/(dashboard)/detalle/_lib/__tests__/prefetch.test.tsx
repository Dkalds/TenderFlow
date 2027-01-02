/**
 * Paridad del prefetch de Licitaciones con la pantalla: misma clave y misma
 * ruta. Si divergen, el servidor paga la petición y el navegador la repite.
 */
import { expect, it, vi } from "vitest";
import { renderHook, waitFor } from "@testing-library/react";
import { conAmbito } from "@/test/con-ambito";
import { crearQueryClientDePrueba } from "@/test/query-client";
import { apiResponde, callUrl } from "@/test/respuesta-api";

vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams() }));
vi.mock("@/hooks/use-organization", () => ({
  useActiveOrganizationId: () => 7,
  organizacionResuelta: () => true,
}));

import { useFichaAbierta } from "../../_hooks/use-ficha-abierta";
import { consultasDetalle } from "../prefetch";

it.each([{}, { tecnologia: "SAP" }, { plazo: "cerradas", q: "erp" }])(
  "la lista no se adelanta: lleva el Score de la organización o pesa megas (%j)",
  (search) => expect(consultasDetalle(search)).toEqual([]),
);

it("la ficha que abre la URL, con la clave y la ruta que pide la pantalla", async () => {
  const fetchMock = apiResponde(200, { id_externo: "2026/0410", titulo: "Una" });
  const client = crearQueryClientDePrueba();
  const [ficha, ...mas] = consultasDetalle({ plazo: "todas", lic: "2026/0410", ficha: "completa" });
  expect(mas).toEqual([]);

  renderHook(() => useFichaAbierta("2026/0410", { errorEnLinea: true }), { wrapper: conAmbito("", client) });
  await waitFor(() => expect(client.getQueryState(ficha.queryKey)?.status).toBe("success"));
  expect(fetchMock.mock.calls.map((call) => callUrl(call))).toContain(ficha.path);
});
