/** F1.6 — el filtro por etiqueta que comparten Oportunidades, el Radar y Detalle. */
import { act, render, renderHook, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";
import { conProveedores } from "@/test/proveedores";

vi.mock("@/hooks/use-organization", () => ({
  organizacionResuelta: (id: unknown) => id !== undefined,
  useActiveOrganizationId: () => 3,
}));

import {
  FiltroEtiquetaSelect,
  TODAS_LAS_ETIQUETAS,
  pasaFiltroEtiqueta,
  useFiltroEtiqueta,
} from "@/components/etiquetas/filtro-etiqueta";

const Q4 = { id: 7, nombre: "Q4", color: "#2563eb" };

function stubApi(etiquetas: unknown[], por_objeto: Record<string, unknown[]> = {}) {
  const fn = vi.fn(async (input: RequestInfo | URL) =>
    jsonResponse(callUrl([input]).includes("/etiquetas/por-objeto") ? { por_objeto } : etiquetas),
  );
  vi.stubGlobal("fetch", fn);
  return fn;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

it("pasaFiltroEtiqueta: «todas» no filtra; una etiqueta exige que el objeto la lleve", () => {
  expect(pasaFiltroEtiqueta(undefined, TODAS_LAS_ETIQUETAS)).toBe(true);
  expect(pasaFiltroEtiqueta([Q4], "7")).toBe(true);
  expect(pasaFiltroEtiqueta([Q4], "8")).toBe(false);
  expect(pasaFiltroEtiqueta(undefined, "7")).toBe(false);
});

it("useFiltroEtiqueta: no pide etiquetas por objeto hasta que se filtra, y entonces filtra lo cargado", async () => {
  const fetch = stubApi([Q4], { "LIC-1": [Q4], "LIC-2": [] });
  const porObjeto = () => fetch.mock.calls.map(callUrl).filter((url) => url.includes("por-objeto"));
  const { result } = renderHook(() => useFiltroEtiqueta("favorito", ["LIC-1", "LIC-2"]), {
    wrapper: conProveedores(),
  });
  expect(result.current.pasa("LIC-2")).toBe(true);
  expect(porObjeto()).toEqual([]);

  act(() => result.current.setFiltro("7"));
  // Mientras carga, nada pasa: filtrar es excluir, no «todo hasta saber».
  expect(result.current.pasa("LIC-1")).toBe(false);
  await waitFor(() => expect(result.current.pasa("LIC-1")).toBe(true));
  expect(result.current.pasa("LIC-2")).toBe(false);
  expect(porObjeto()[0]).toContain("organization_id=3");
});

describe("FiltroEtiquetaSelect", () => {
  const pintar = () =>
    render(<FiltroEtiquetaSelect value="todas" onChange={() => {}} alcance="en esta página" />, {
      wrapper: conProveedores(),
    });

  it("sin etiquetas en la organización no se pinta", async () => {
    const fetch = stubApi([]);
    const { container } = pintar();
    await waitFor(() => expect(fetch).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  it("con etiquetas dice qué filtra en su nombre accesible", async () => {
    stubApi([Q4]);
    pintar();
    expect(await screen.findByRole("combobox", { name: "Filtrar por etiqueta en esta página" })).toBeInTheDocument();
  });
});
