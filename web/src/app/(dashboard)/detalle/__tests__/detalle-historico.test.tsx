/**
 * El histórico de Licitaciones: que la tabla, la ficha, la selección y la URL
 * se muevan juntas. La tabla, la barra, el pie y las consultas van de verdad; las
 * piezas diferidas, con dobles: solo importa cuándo aparecen y qué hacen al cerrarse.
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { withNuqsTestingAdapter } from "nuqs/adapters/testing";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { licitacionKeys } from "@/lib/query-keys";
import { conProveedores } from "@/test/proveedores";
import { crearQueryClientDePrueba } from "@/test/query-client";
import { pedidas, respuesta, servir } from "@/test/respuesta-api";
import { router } from "@/test/navegacion-superficial";

const h = vi.hoisted(() => ({ modo: "anclado" as "anclado" | "tarjeta", seguir: vi.fn(async () => true) }));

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
    licitacion: { titulo: string; score?: number } | null;
    onClose: () => void;
    onExpandir: () => void;
  }) =>
    licitacion && (
      <aside aria-label="Inspector">
        {licitacion.titulo}, {licitacion.score ?? "sin"} puntos
        <button onClick={onClose}>cerrar inspector</button>
        <button onClick={onExpandir}>expandir</button>
      </aside>
    ),
}));
vi.mock("../_components/detalle-ficha-completa", () => ({
  DetalleFichaCompleta: (props: { idExterno: string; rotuloVolver?: string; onVolver: () => void }) => (
    <article aria-label="Ficha completa">
      {props.idExterno}
      <button onClick={props.onVolver}>{props.rotuloVolver ?? "volver"}</button>
    </article>
  ),
}));
vi.mock("../_components/detalle-comparador", () => ({
  DetalleComparador: ({ filas }: { filas: { id_externo: string }[] }) => (
    <section aria-label="Comparador">{filas.map((f) => f.id_externo).join(",")}</section>
  ),
}));

import { DetalleHistorico } from "../_components/detalle-historico";
import { consultasDetalle } from "../_lib/prefetch";
import { row } from "./detalle-fixtures";

/** API doblada: dos páginas por cursor; con `ccaa=Ceuta` no hay nada. */
function contestar(ruta: string) {
  const url = new URL(ruta, "http://x");
  if (url.pathname.endsWith("/analytics/scoring")) {
    const ids = url.searchParams.get("ids")!.split(",");
    return { opportunities: ids.map((id_externo) => ({ id_externo, score: id_externo === "EXP-9" ? 77 : 40 })) };
  }
  if (url.pathname.endsWith("/licitaciones/cursor")) {
    if (url.searchParams.get("ccaa") === "Ceuta") return { items: [], has_more: false, total: 0 };
    const p = url.searchParams.get("cursor") ? 2 : 1;
    return {
      items: ["a", "b"].map((x) => row({ id_externo: `${p}${x}`, titulo: `Licitación ${p}${x}` })),
      has_more: p === 1,
      next_cursor: p === 1 ? "c1" : null,
      ...(p === 1 ? { total: 40 } : {}),
    };
  }
  const id = /\/licitaciones\/([^/]+)$/.exec(url.pathname)?.[1];
  return id ? row({ id_externo: id, titulo: `Ficha de ${id}` }) : [];
}
let api: ReturnType<typeof servir>;

/** Pinta la vista; devuelve la lectura de los parámetros de la URL tras el último cambio. */
function pintar(searchParams = "", client = crearQueryClientDePrueba()) {
  const onUrlUpdate = vi.fn();
  const Nuqs = withNuqsTestingAdapter({ searchParams, onUrlUpdate, hasMemory: true });
  render(
    <Nuqs>
      <DetalleHistorico />
    </Nuqs>,
    { wrapper: conProveedores(client) },
  );
  return () => (onUrlUpdate.mock.calls.at(-1)?.[0].searchParams ?? new URLSearchParams()) as URLSearchParams;
}

const pulsar = async (name: string | RegExp) => fireEvent.click(await screen.findByRole("button", { name }));
const casilla = (id: string) => screen.findByRole("checkbox", { name: `Seleccionar Licitación ${id}` });
/** Lo que se desplaza con la tabla dentro. */
const caja = () => screen.getByRole("table").closest<HTMLElement>(".overflow-auto")!;
const seleccionarLasDos = async () => {
  for (const id of ["1a", "1b"]) fireEvent.click(await casilla(id));
};

beforeEach(() => {
  h.modo = "anclado";
  localStorage.clear();
  api = servir(contestar);
});

describe("DetalleHistorico — paridad con el prefetch del servidor", () => {
  // Las mismas URL que `_lib/__tests__/prefetch.test.tsx`, que compara el
  // prefetch con los hooks sueltos: aquí, con lo que pide la vista entera.
  it.each([
    "?historico=1",
    "?tecnologia=SAP&ccaa=MD&cierre_hasta=2026-08-27",
    "?historico=1&q=erp&solo_abiertas=true&cierre_desde=27/08/2026&importe_min=1000",
    "?historico=1&estado=PUB,EV&lic=2026%2F0410&ficha=completa",
  ])("con %j lo primero que pide es lo que el servidor adelantó", async (search) => {
    pintar(search);

    const adelantadas = consultasDetalle(Object.fromEntries(new URLSearchParams(search))).map((c) => `GET ${c.path}`);
    await waitFor(() => expect(pedidas(api, " /api/v1/licitaciones/")).toEqual(adelantadas));
  });
});

describe("DetalleHistorico — tabla y paginación", () => {
  it("pasa a la página siguiente con el cursor de esta y el pie conserva el total", async () => {
    pintar();
    expect(await screen.findByText("Licitación 1a")).toBeInTheDocument();
    expect(screen.getByText("Mostrando 1–25 de 40")).toBeInTheDocument();
    const paginas = within(screen.getByRole("navigation", { name: "Paginación" }));
    expect(paginas.getByRole("button", { name: "Página anterior" })).toBeDisabled();

    fireEvent.click(paginas.getByRole("button", { name: "Página siguiente" }));

    expect(await screen.findByText("Licitación 2a")).toBeInTheDocument();
    expect(screen.getByText("Mostrando 26–40 de 40")).toBeInTheDocument();
    expect(paginas.getByRole("button", { name: "Página siguiente" })).toBeDisabled();
    expect(pedidas(api, "cursor=c1")).not.toHaveLength(0);

    fireEvent.click(paginas.getByRole("button", { name: "Primera página" }));
    expect(await screen.findByText("Licitación 1a")).toBeInTheDocument();
  });

  it("sin resultados, limpiar quita el ámbito y también el recorte por cierre", async () => {
    const url = pintar("?ccaa=Ceuta&cierre_desde=2026-03-01&cierre_hasta=2026-03-07");
    await pulsar("Limpiar ámbito y recorte");

    expect(await screen.findByText("Licitación 1a")).toBeInTheDocument();
    for (const clave of ["ccaa", "cierre_desde", "cierre_hasta"]) expect(url().has(clave)).toBe(false);
  });
});

describe("DetalleHistorico — ficha", () => {
  it("abrir una fila la deja en la URL y cerrarla la quita", async () => {
    const url = pintar();
    fireEvent.click(await screen.findByText("Licitación 1b"));

    expect(await screen.findByRole("complementary", { name: "Inspector" })).toHaveTextContent("Ficha de 1b");
    expect(url().get("lic")).toBe("1b");

    await pulsar("cerrar inspector");
    await waitFor(() => expect(url().has("lic")).toBe(false));
    await waitFor(() => expect(screen.queryByRole("complementary", { name: "Inspector" })).toBeNull());
  });

  it("si falla el refresco con el inspector abierto, la tabla no recupera las columnas que no caben", async () => {
    const client = crearQueryClientDePrueba();
    pintar("?lic=1a", client);
    expect(await screen.findByRole("complementary", { name: "Inspector" })).toBeInTheDocument();
    const columnas = screen.getAllByRole("columnheader").length;

    api.mockImplementation(async () => respuesta(500, {}));
    const clave = licitacionKeys.detail("1a");
    await client.invalidateQueries({ queryKey: clave });
    await waitFor(() => expect(client.getQueryState(clave)?.status).toBe("error"));

    expect(screen.getByRole("complementary", { name: "Inspector" })).toBeInTheDocument();
    expect(screen.getAllByRole("columnheader")).toHaveLength(columnas);
  });

  it("la ficha completa sustituye a la tabla, y volver regresa al inspector y a la altura en que estaba", async () => {
    const url = pintar("?lic=1a");
    fireEvent.scroll(caja(), { target: { scrollTop: 640 } });
    await pulsar("expandir");

    expect(await screen.findByRole("article", { name: "Ficha completa" })).toBeInTheDocument();
    expect(screen.queryByRole("table")).toBeNull();

    await pulsar("volver");
    expect(await screen.findByRole("complementary", { name: "Inspector" })).toBeInTheDocument();
    expect(url().get("lic")).toBe("1a");
    expect(caja().scrollTop).toBe(640);
  });

  it("en móvil la ficha es la completa, y volver lleva a la tabla", async () => {
    h.modo = "tarjeta";
    const url = pintar("?lic=1a");
    expect(await screen.findByRole("article", { name: "Ficha completa" })).toHaveTextContent("1a");

    await pulsar("volver");
    expect(await screen.findByText("Licitación 1a")).toBeInTheDocument();
    await waitFor(() => expect(url().has("lic")).toBe(false));
  });

  it("la que no está en la página pide su puntuación; la que está, usa la de la tabla", async () => {
    pintar("?lic=EXP-9");
    await waitFor(() =>
      expect(screen.getByRole("complementary", { name: "Inspector" })).toHaveTextContent("Ficha de EXP-9, 77 puntos"),
    );

    fireEvent.click(await screen.findByText("Licitación 1b"));
    await waitFor(() =>
      expect(screen.getByRole("complementary", { name: "Inspector" })).toHaveTextContent("Ficha de 1b, 40 puntos"),
    );
    expect(pedidas(api, "/analytics/scoring").map((p) => new URLSearchParams(p.split("?")[1]).get("ids"))).toEqual(
      expect.arrayContaining(["1a,1b", "EXP-9"]),
    );
    expect(pedidas(api, "/analytics/scoring")).toHaveLength(2);
  });

  it("abierta desde el Radar, volver y Esc llevan al Radar con ella", async () => {
    pintar("?lic=1a&ficha=completa&origen=%2Fradar");
    await pulsar("Volver al Radar");
    expect(router.push).toHaveBeenLastCalledWith("/radar?ver=1a");

    router.push.mockClear();
    fireEvent.keyDown(window, { key: "Escape" });
    expect(router.push).toHaveBeenLastCalledWith("/radar?ver=1a");
  });

  it("la pestaña del navegador lleva el nombre de la ficha, y al cerrarla vuelve el de la pantalla", async () => {
    document.title = "Licitaciones | Outvey";
    pintar("?lic=1a");
    await waitFor(() => expect(document.title).toBe("Ficha de 1a · 1a | Outvey"));

    await pulsar("cerrar inspector");
    await waitFor(() => expect(document.title).toBe("Licitaciones | Outvey"));
  });
});

describe("DetalleHistorico — selección", () => {
  it("compara las marcadas, y limpiar cierra también el comparador", async () => {
    pintar();
    await seleccionarLasDos();
    await pulsar("Comparar (2)");
    expect(await screen.findByRole("region", { name: "Comparador" })).toHaveTextContent("1a,1b");

    fireEvent.click(screen.getAllByRole("button", { name: "Limpiar selección" })[0]);
    await waitFor(() => expect(screen.queryByRole("region", { name: "Comparador" })).toBeNull());
    expect(await casilla("1a")).not.toBeChecked();
  });

  it("seguir en bloque sigue cada una y suelta la selección", async () => {
    pintar();
    await seleccionarLasDos();
    await pulsar("Seguir");

    expect(h.seguir.mock.calls).toEqual([["1a"], ["1b"]]);
    expect(await casilla("1b")).not.toBeChecked();
  });
});
