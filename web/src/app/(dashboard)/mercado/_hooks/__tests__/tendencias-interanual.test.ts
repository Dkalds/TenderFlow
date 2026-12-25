/**
 * La web se despliega antes que la API: una respuesta sin `fuentes_comparadas`
 * trae una variación que mezcla fuentes nuevas y no se puede enseñar.
 */
import { renderHook } from "@testing-library/react";
import { expect, it, vi } from "vitest";

const h = vi.hoisted(() => ({ trends: {} as unknown }));

vi.mock("@/hooks/use-filtered-query", () => ({
  useFilteredQuery: ([, recurso]: string[]) => ({
    data: recurso === "trends" ? h.trends : undefined,
    isLoading: false,
    error: null,
    refetch: vi.fn(),
  }),
}));

import { useTendenciasView } from "../use-tendencias-view";

const VARIACION = { variacion_licitaciones: 30.2, variacion_importe: 1002.4 };

it.each([
  ["las nombra", { ...VARIACION, fuentes_comparadas: ["pscp"] }, 30.2, 1002.4],
  ["no las nombra", VARIACION, null, null],
])("la variación solo se da si la API %s", (_caso, trends, licitaciones, importe) => {
  h.trends = trends;
  const { result } = renderHook(() => useTendenciasView());
  expect([result.current.yoyCount, result.current.yoyImporte]).toEqual([licitaciones, importe]);
});
