import { act, renderHook } from "@testing-library/react";
import { NuqsTestingAdapter } from "nuqs/adapters/testing";
import { expect, it } from "vitest";
import { useRadarFiltros } from "../use-radar-filtros";

// La campana enlaza al Radar filtrado aunque ya se esté en él. En «Siguiendo» el
// filtro no se aplica: sin volver a la bandeja, abrir el aviso no hacía nada.
it("poner «De mis alertas» desde otro segmento vuelve a la bandeja, y quitarlo no lo mueve", () => {
  const { result } = renderHook(() => useRadarFiltros(), {
    wrapper: ({ children }) => <NuqsTestingAdapter hasMemory>{children}</NuqsTestingAdapter>,
  });
  act(() => result.current.setSegment("siguiendo"));
  act(() => result.current.setDeMisAlertas(true));
  expect(result.current).toMatchObject({ deMisAlertas: true, segment: "bandeja" });

  act(() => result.current.setSegment("todas"));
  act(() => result.current.setDeMisAlertas(false));
  expect(result.current).toMatchObject({ deMisAlertas: false, segment: "todas" });
});
