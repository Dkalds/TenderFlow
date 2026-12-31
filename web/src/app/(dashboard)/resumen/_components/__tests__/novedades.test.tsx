/**
 * Una sola idea de «nuevo» en el mercado: desde tu última visita, en tu ámbito.
 * La tarjeta tiene sus propios tests en `atencion-cards.test.tsx`.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import { conProveedores } from "@/test/proveedores";
import { crearQueryClientDePrueba } from "@/test/query-client";

const h = vi.hoisted(() => ({
  params: {} as Record<string, string>,
  timeline: [] as Record<string, unknown>[],
}));

const fetchWithAuth = vi.hoisted(() =>
  vi.fn((url: string) => {
    if (url.includes("/resumen/novedades")) {
      return Promise.resolve({ count: 0, sample: [], desde: "2026-09-29T08:15:00+00:00" });
    }
    if (url.includes("/resumen/timeline")) {
      return Promise.resolve({ items: h.timeline, total: h.timeline.length, muestreado: false });
    }
    return new Promise(() => {});
  }),
);
const apiMutate = vi.hoisted(() => vi.fn());

vi.mock("@/lib/api-client", () => ({ fetchWithAuth, apiMutate, apiGet: vi.fn() }));
vi.mock("@/lib/filters", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/filters")>()),
  useFilterParams: () => h.params,
  useFilters: () => ({ rango: { desde: null, hasta: null } }),
}));

import { useNovedades } from "../../_hooks/use-novedades";
import { useMarcarVisto } from "../../_hooks/use-desde-ultima-visita";
import { UltimasPublicaciones } from "../ultimas-publicaciones";

function fila(id: string, fecha_publicacion: string, fuente = "placsp") {
  return {
    id_externo: id,
    titulo: `Expediente ${id}`,
    importe: 1000,
    fecha_publicacion,
    estado: "PUB",
    organo_contratacion: "Ministerio",
    tipo_contrato: "2",
    ccaa: "Madrid",
    fuente,
  };
}
const NUEVA = fila("NUEVA", "2026-09-30T09:00:00+00:00");
const VIEJA = fila("VIEJA", "2026-09-20T09:00:00+00:00");

afterEach(() => {
  h.params = {};
});

it("las novedades se piden con el ámbito de la barra, y «marcar visto» las vuelve a pedir", async () => {
  apiMutate.mockResolvedValue({ visto_en: "2026-10-01T10:00:00+00:00" });
  h.params = { ccaa: "Madrid", estado: "PUB" };
  const wrapper = conProveedores(crearQueryClientDePrueba());
  const novedades = renderHook(() => useNovedades(), { wrapper });
  await waitFor(() => expect(novedades.result.current.data).toBeDefined());
  expect(fetchWithAuth).toHaveBeenCalledTimes(1);

  const marcar = renderHook(() => useMarcarVisto(), { wrapper });
  await act(() => marcar.result.current.mutateAsync());

  await waitFor(() => expect(fetchWithAuth).toHaveBeenCalledTimes(2));
  for (const [url] of fetchWithAuth.mock.calls) {
    expect(url).toContain("/resumen/novedades");
    expect(url).toContain("ccaa=Madrid");
    expect(url).toContain("estado=PUB");
  }
});

describe("UltimasPublicaciones", () => {
  // La tabla (escritorio) y las fichas (teléfono) se pintan las dos: el CSS decide.
  async function pintar(...filas: ReturnType<typeof fila>[]) {
    h.timeline = filas;
    render(<UltimasPublicaciones />, { wrapper: conProveedores() });
    const tabla = () => within(screen.getByRole("table"));
    await tabla().findByText(filas.at(-1)!.titulo);
    return tabla;
  }

  it("explica el punto de las filas nuevas, y «Nuevas» deja solo esas", async () => {
    const tabla = await pintar(NUEVA, VIEJA);
    expect(await screen.findByText("nuevas desde tu última visita")).toBeInTheDocument();
    expect(tabla().getAllByText("Nueva desde tu última visita.")).toHaveLength(1);

    fireEvent.click(await screen.findByRole("button", { name: /^Nuevas/ }));
    expect(tabla().getByText("Expediente NUEVA")).toBeInTheDocument();
    expect(tabla().queryByText("Expediente VIEJA")).not.toBeInTheDocument();
  });

  it("sin filas nuevas no hay leyenda que explicar", async () => {
    await pintar(VIEJA);
    expect(screen.queryByText("nuevas desde tu última visita")).not.toBeInTheDocument();
  });

  it("dice cuándo cierra lo que admite oferta, y el estado solo cuando no es «Publicada»", async () => {
    const abierta = { ...fila("ABIERTA", "2026-09-20T09:00:00+00:00"), fecha_limite: "2099-01-15" };
    const resuelta = {
      ...fila("RESUELTA", "2026-09-20T09:00:00+00:00"),
      estado: "RES",
      fecha_limite: "2099-01-15",
    };
    const tabla = await pintar(abierta, resuelta, VIEJA);
    const celdas = (id: string) => tabla().getByText(`Expediente ${id}`).closest("tr")!;

    expect(tabla().getByRole("columnheader", { name: /Cierra/ })).toBeInTheDocument();
    expect(celdas("ABIERTA")).toHaveTextContent(/15 ene 2099\s*\d+ d/);
    expect(celdas("RESUELTA")).toHaveTextContent(/Resuelta.*15 ene 2099/);
    expect(celdas("RESUELTA")).not.toHaveTextContent(/2099\s*\d+ d/);
    // Una API anterior no manda la fecha límite.
    expect(celdas("VIEJA")).toHaveTextContent("—");
    expect(tabla().queryByText("Publicada")).not.toBeInTheDocument();
  });

  it("dice de qué portal viene cada expediente", async () => {
    const tabla = await pintar(fila("T1", "2026-09-20T09:00:00+00:00", "ted"), VIEJA);
    expect(tabla().getByRole("columnheader", { name: /Origen/ })).toBeInTheDocument();
    expect(tabla().getByText("TED")).toBeInTheDocument();
    expect(tabla().getByText("PLACSP")).toBeInTheDocument();
  });
});
