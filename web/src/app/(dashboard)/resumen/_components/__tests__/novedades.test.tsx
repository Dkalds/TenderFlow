/** Una sola idea de «nuevo» en el mercado: desde tu última visita, en tu ámbito. */
import { act, renderHook, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { useMarcarVisto } from "@/app/(dashboard)/mi-watchlist/_hooks/use-desde-ultima-visita";
import { conAmbito } from "@/test/con-ambito";
import { pedidas, servir } from "@/test/respuesta-api";
import { useNovedades } from "../../_hooks/use-novedades";

vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams() }));

it("se piden las que siguen en plazo dentro del ámbito de la barra, y «marcar visto» las vuelve a pedir", async () => {
  const api = servir((_url, metodo) =>
    metodo === "GET"
      ? { count: 0, sample: [], desde: "2026-09-29T08:15:00+00:00" }
      : { visto_en: "2026-10-01T10:00:00+00:00" },
  );
  const wrapper = conAmbito("?ccaa=Madrid&estado=PUB");
  const novedades = renderHook(() => useNovedades(), { wrapper });
  await waitFor(() => expect(novedades.result.current.data).toBeDefined());
  const consulta = "GET /api/v1/analytics/resumen/novedades?";
  expect(pedidas(api, consulta)).toHaveLength(1);

  const marcar = renderHook(() => useMarcarVisto(), { wrapper });
  await act(() => marcar.result.current.mutateAsync());

  await waitFor(() => expect(pedidas(api, consulta)).toHaveLength(2));
  for (const url of pedidas(api, consulta)) {
    expect(Object.fromEntries(new URL(url.split(" ")[1], "http://x").searchParams)).toEqual({
      ccaa: "Madrid",
      estado: "PUB",
      solo_abiertas: "true",
      en_plazo: "true",
    });
  }
});
