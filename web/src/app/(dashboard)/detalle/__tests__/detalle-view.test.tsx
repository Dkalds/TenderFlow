/**
 * La composición de Licitaciones: que la tabla, la ficha, la selección y la URL
 * se muevan juntas. Cada bloque tiene su propio test; aquí van de verdad la
 * tabla, la barra, el pie y las consultas, y con dobles las piezas diferidas,
 * de las que solo importa cuándo aparecen y qué hacen al cerrarse.
 */
import { QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { withNuqsTestingAdapter } from "nuqs/adapters/testing";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import { callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";
import { licitacionKeys } from "@/lib/query-keys";
import { crearQueryClientDePrueba } from "@/test/query-client";

const h = vi.hoisted(() => ({ modo: "anclado" as "anclado" | "tarjeta", seguir: vi.fn() }));

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));
vi.mock("../../radar/_hooks/use-media-query", () => ({ useModoInspector: () => h.modo }));
vi.mock("@/hooks/use-organization", () => ({
  organizacionResuelta: (id: unknown) => id !== undefined,
  useActiveOrganizationId: () => 3,
}));
vi.mock("@/hooks/use-seguimiento", () => ({
  useSeguimiento: () => ({
    ids: new Set<string>(),
    sigue: () => false,
    alternar: vi.fn(),
    seguir: h.seguir,
    dejar: vi.fn(),
    isLoading: false,
    enVuelo: false,
  }),
}));
vi.mock("../_components/detalle-inspector-panel", () => ({
  DetalleInspectorPanel: ({
    licitacion,
    onClose,
    onExpandir,
  }: {
    licitacion: { titulo: string } | null;
    onClose: () => void;
    onExpandir: () => void;
  }) =>
    licitacion && (
      <aside aria-label="Inspector">
        {licitacion.titulo}
        <button onClick={onClose}>cerrar inspector</button>
        <button onClick={onExpandir}>expandir</button>
      </aside>
    ),
}));
vi.mock("../_components/detalle-ficha-completa", () => ({
  DetalleFichaCompleta: ({ idExterno, onVolver }: { idExterno: string; onVolver: () => void }) => (
    <article aria-label="Ficha completa">
      {idExterno}
      <button onClick={onVolver}>volver</button>
    </article>
  ),
}));
vi.mock("../_components/detalle-comparador", () => ({
  DetalleComparador: ({ filas, onClose }: { filas: { id_externo: string }[]; onClose: () => void }) => (
    <section aria-label="Comparador">
      {filas.map((f) => f.id_externo).join(",")}
      <button onClick={onClose}>cerrar comparador</button>
    </section>
  ),
}));

import { DetalleView } from "../_components/detalle-view";
import { consultasDetalle } from "../_lib/prefetch";
import { row } from "./detalle-fixtures";

/** API doblada: dos páginas por cursor; con `ccaa=Ceuta` no hay nada. */
function stubApi() {
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(callUrl([input, init]), "http://x");
    if (url.pathname.endsWith("/analytics/scoring")) return jsonResponse({ opportunities: [] });
    if (url.pathname.endsWith("/licitaciones/cursor")) {
      if (url.searchParams.get("ccaa") === "Ceuta") return jsonResponse({ items: [], has_more: false, total: 0 });
      const p = url.searchParams.get("cursor") ? 2 : 1;
      return jsonResponse({
        items: ["a", "b"].map((x) => row({ id_externo: `${p}${x}`, titulo: `Licitación ${p}${x}` })),
        has_more: p === 1,
        next_cursor: p === 1 ? "c1" : null,
        ...(p === 1 ? { total: 40 } : {}),
      });
    }
    const id = /\/licitaciones\/([^/]+)$/.exec(url.pathname)?.[1];
    if (id) return jsonResponse(row({ id_externo: id, titulo: `Ficha de ${id}` }));
    return jsonResponse([]);
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}

function pintar(searchParams = "") {
  const onUrlUpdate = vi.fn();
  const Nuqs = withNuqsTestingAdapter({ searchParams, onUrlUpdate, hasMemory: true });
  const client = crearQueryClientDePrueba();
  render(
    <Nuqs>
      <QueryClientProvider client={client}>
        <TooltipProvider>
          <DetalleView />
        </TooltipProvider>
      </QueryClientProvider>
    </Nuqs>,
  );
  return {
    client,
    /** Parámetros de la URL tras el último cambio. */
    url: () => (onUrlUpdate.mock.calls.at(-1)?.[0].searchParams ?? new URLSearchParams()) as URLSearchParams,
  };
}

const seleccionar = async (...ids: string[]) => {
  for (const id of ids) fireEvent.click(await screen.findByRole("checkbox", { name: `Seleccionar Licitación ${id}` }));
};

beforeEach(() => {
  h.modo = "anclado";
  h.seguir.mockClear();
  localStorage.clear();
});
afterEach(() => vi.unstubAllGlobals());

describe("DetalleView — paridad con el prefetch del servidor", () => {
  // Las mismas URL que `_lib/__tests__/prefetch.test.tsx`, que compara el
  // prefetch con los hooks sueltos: aquí, con lo que pide la vista entera.
  it.each([
    "",
    "?tecnologia=SAP&ccaa=MD&cierre_hasta=2026-08-27",
    "?q=erp&solo_abiertas=true&cierre_desde=27/08/2026&importe_min=1000",
    "?estado=PUB,EV&lic=2026%2F0410&ficha=completa",
  ])("con %j lo primero que pide es lo que el servidor adelantó", async (search) => {
    const fetch = stubApi();
    pintar(search);

    const adelantadas = consultasDetalle(Object.fromEntries(new URLSearchParams(search))).map((c) => c.path);
    await waitFor(() =>
      expect(fetch.mock.calls.map((c) => callUrl(c)).filter((u) => u.startsWith("/api/v1/licitaciones/"))).toEqual(
        adelantadas,
      ),
    );
  });
});

describe("DetalleView — tabla y paginación", () => {
  it("pasa a la página siguiente con el cursor de esta y el pie conserva el total", async () => {
    const fetch = stubApi();
    pintar();
    expect(await screen.findByText("Licitación 1a")).toBeInTheDocument();
    expect(screen.getByText("Mostrando 1–25 de 40")).toBeInTheDocument();
    const paginas = within(screen.getByRole("navigation", { name: "Paginación" }));
    expect(paginas.getByRole("button", { name: "Página anterior" })).toBeDisabled();

    fireEvent.click(paginas.getByRole("button", { name: "Página siguiente" }));

    expect(await screen.findByText("Licitación 2a")).toBeInTheDocument();
    expect(screen.getByText("Mostrando 26–40 de 40")).toBeInTheDocument();
    expect(paginas.getByRole("button", { name: "Página siguiente" })).toBeDisabled();
    expect(fetch.mock.calls.some((c) => callUrl(c).includes("cursor=c1"))).toBe(true);

    fireEvent.click(paginas.getByRole("button", { name: "Primera página" }));
    expect(await screen.findByText("Licitación 1a")).toBeInTheDocument();
  });

  it("sin resultados, limpiar quita el ámbito y también el recorte por cierre", async () => {
    stubApi();
    const { url } = pintar("?ccaa=Ceuta&cierre_desde=2026-03-01&cierre_hasta=2026-03-07");
    fireEvent.click(await screen.findByRole("button", { name: "Limpiar ámbito y recorte" }));

    expect(await screen.findByText("Licitación 1a")).toBeInTheDocument();
    for (const clave of ["ccaa", "cierre_desde", "cierre_hasta"]) expect(url().has(clave)).toBe(false);
  });
});

describe("DetalleView — ficha", () => {
  it("abrir una fila la deja en la URL y cerrarla la quita", async () => {
    stubApi();
    const { url } = pintar();
    fireEvent.click(await screen.findByText("Licitación 1b"));

    expect(await screen.findByRole("complementary", { name: "Inspector" })).toHaveTextContent("Ficha de 1b");
    expect(url().get("lic")).toBe("1b");

    fireEvent.click(screen.getByRole("button", { name: "cerrar inspector" }));
    await waitFor(() => expect(url().has("lic")).toBe(false));
    await waitFor(() => expect(screen.queryByRole("complementary", { name: "Inspector" })).toBeNull());
  });

  it("si falla el refresco con el inspector abierto, la tabla no recupera las columnas que no caben", async () => {
    const api = stubApi();
    const { client } = pintar("?lic=1a");
    expect(await screen.findByRole("complementary", { name: "Inspector" })).toBeInTheDocument();
    const columnas = screen.getAllByRole("columnheader").length;

    api.mockImplementation(async () => new Response("{}", { status: 500 }));
    const clave = licitacionKeys.detail("1a");
    await client.invalidateQueries({ queryKey: clave });
    await waitFor(() => expect(client.getQueryState(clave)?.status).toBe("error"));

    expect(screen.getByRole("complementary", { name: "Inspector" })).toBeInTheDocument();
    expect(screen.getAllByRole("columnheader")).toHaveLength(columnas);
  });

  it("la ficha completa sustituye a la tabla, y volver regresa al inspector", async () => {
    stubApi();
    const { url } = pintar("?lic=1a");
    fireEvent.click(await screen.findByRole("button", { name: "expandir" }));

    expect(await screen.findByRole("article", { name: "Ficha completa" })).toBeInTheDocument();
    expect(screen.queryByRole("table")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "volver" }));
    expect(await screen.findByRole("complementary", { name: "Inspector" })).toBeInTheDocument();
    expect(url().get("lic")).toBe("1a");
  });

  it("en móvil la ficha es la completa, y volver lleva a la tabla", async () => {
    h.modo = "tarjeta";
    stubApi();
    const { url } = pintar("?lic=1a");
    expect(await screen.findByRole("article", { name: "Ficha completa" })).toHaveTextContent("1a");

    fireEvent.click(screen.getByRole("button", { name: "volver" }));
    expect(await screen.findByText("Licitación 1a")).toBeInTheDocument();
    await waitFor(() => expect(url().has("lic")).toBe(false));
  });
});

describe("DetalleView — selección", () => {
  it("compara las marcadas, y limpiar cierra también el comparador", async () => {
    stubApi();
    pintar();
    await seleccionar("1a", "1b");
    fireEvent.click(await screen.findByRole("button", { name: "Comparar (2)" }));
    expect(await screen.findByRole("region", { name: "Comparador" })).toHaveTextContent("1a,1b");

    fireEvent.click(screen.getAllByRole("button", { name: "Limpiar selección" })[0]);
    await waitFor(() => expect(screen.queryByRole("region", { name: "Comparador" })).toBeNull());
    expect(screen.getByRole("checkbox", { name: "Seleccionar Licitación 1a" })).not.toBeChecked();
  });

  it("seguir en bloque sigue cada una y suelta la selección", async () => {
    stubApi();
    pintar();
    await seleccionar("1a", "1b");
    fireEvent.click(await screen.findByRole("button", { name: /^Seguir/ }));

    expect(h.seguir.mock.calls).toEqual([["1a"], ["1b"]]);
    expect(screen.getByRole("checkbox", { name: "Seleccionar Licitación 1b" })).not.toBeChecked();
  });
});
