import { act, renderHook } from "@testing-library/react";
import { NuqsTestingAdapter } from "nuqs/adapters/testing";
import { expect, it } from "vitest";
import { useRadarFiltros } from "../use-radar-filtros";

// La campana, Mi perfil y el correo enlazan al Radar filtrado aunque ya se esté en él. En
// «Siguiendo» el filtro no se aplica: sin volver a la bandeja, abrir el aviso no hacía nada.
it.each([
  ["De mis alertas", "deMisAlertas", "setDeMisAlertas"],
  ["Para ti", "paraTi", "setParaTi"],
] as const)("poner «%s» desde otro segmento vuelve a la bandeja, y quitarlo no lo mueve", (_nombre, filtro, poner) => {
  const { result } = renderHook(() => useRadarFiltros(), {
    wrapper: ({ children }) => <NuqsTestingAdapter hasMemory>{children}</NuqsTestingAdapter>,
  });
  act(() => result.current.setSegment("siguiendo"));
  act(() => result.current[poner](true));
  expect(result.current).toMatchObject({ [filtro]: true, segment: "bandeja" });

  act(() => result.current.setSegment("todas"));
  act(() => result.current[poner](false));
  expect(result.current).toMatchObject({ [filtro]: false, segment: "todas" });
});
