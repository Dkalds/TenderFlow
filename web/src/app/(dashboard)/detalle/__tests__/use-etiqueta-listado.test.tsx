/** CU-28 — en Detalle la etiqueta filtra en servidor: un parámetro más del listado, con su organización. */
import { expect, it, vi } from "vitest";
import { act, renderHook } from "@testing-library/react";
import { TODAS_LAS_ETIQUETAS } from "@/components/etiquetas/filtro-etiqueta";
import { useEtiquetaDelListado } from "../_hooks/use-etiqueta-listado";

const organizacion = vi.hoisted(() => ({ id: 7 as number | null }));
vi.mock("@/hooks/use-organization", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-organization")>()),
  useActiveOrganizationId: () => organizacion.id,
}));

it.each([
  ["manda su id y la organización dueña", 7, { etiqueta: "4", organization_id: "7" }],
  ["en la organización personal deja que el servidor la resuelva", null, { etiqueta: "4" }],
])("sin etiqueta no añade nada; con ella, %s", (_, id, params) => {
  organizacion.id = id;
  const { result } = renderHook(() => useEtiquetaDelListado());
  expect(result.current.filtro).toBe(TODAS_LAS_ETIQUETAS);
  expect(result.current.params).toEqual({});

  act(() => result.current.setFiltro("4"));
  expect(result.current.params).toEqual(params);
});
