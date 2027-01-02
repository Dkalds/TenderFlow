/**
 * CU-02 — Licitaciones: que los filtros, el orden, los grupos, la URL y la tabla se
 * muevan juntos. Todo va de verdad (los menús, la lectura de la frase, las consultas)
 * salvo la API y las piezas que ya prueba la ficha.
 */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { withNuqsTestingAdapter } from "nuqs/adapters/testing";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { LiveRegion } from "@/components/live-region";
import { useDensity } from "@/lib/density";
import { licitacionKeys, watchlistKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { router } from "@/test/navegacion-superficial";
import { conPantalla } from "@/test/pantalla";
import { conProveedores } from "@/test/proveedores";
import { crearQueryClientDePrueba } from "@/test/query-client";
import { pedidas, respuesta, servir } from "@/test/respuesta-api";

const h = vi.hoisted(() => ({
  modo: "anclado" as "anclado" | "tarjeta",
  /** La lista de favoritos ya ha llegado. */
  conFavoritos: true,
  seguidas: new Set<string>(),
  seguir: vi.fn<(id: string) => Promise<boolean>>(async () => true),
  dejar: vi.fn(),
}));

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));
vi.mock("../../radar/_hooks/use-media-query", () => ({ useModoInspector: () => h.modo }));
vi.mock("@/hooks/use-organization", () => ({
  organizacionResuelta: (id: unknown) => id !== undefined,
  useActiveOrganizationId: () => 3,
}));
vi.mock("@/hooks/use-seguimiento", () => ({
  useSeguimiento: () => ({
    ids: h.seguidas,
    sigue: (id: string) => h.seguidas.has(id),
    alternar: vi.fn(),
    seguir: h.seguir,
    dejar: h.dejar,
    isLoading: false,
    enVuelo: false,
  }),
}));
vi.mock("../_components/detalle-inspector-panel", () => ({
  DetalleInspectorPanel: (props: {
    licitacion: { titulo: string; score?: number } | null;
    onClose: () => void;
    onExpandir?: () => void;
  }) =>
    props.licitacion && (
      <aside aria-label="Inspector">
        {props.licitacion.titulo}, {props.licitacion.score ?? "sin"} puntos
        <button onClick={props.onClose}>cerrar inspector</button>
        <button onClick={props.onExpandir}>expandir</button>
      </aside>
    ),
}));
vi.mock("../_components/detalle-ficha-completa", () => ({
  DetalleFichaCompleta: (props: { idExterno: string; rotuloVolver?: string; onVolver: () => void }) => (
    <article aria-label="Ficha completa" data-ficha-completa="" tabIndex={-1}>
      {props.idExterno}
      <button onClick={props.onVolver}>{props.rotuloVolver ?? "volver"}</button>
    </article>
  ),
}));
vi.mock("../_components/detalle-comparador", () => ({
  DetalleComparador: ({ filas }: { filas: readonly { id_externo: string }[] }) => (
    <section aria-label="Comparador">{filas.map((f) => f.id_externo).join()}</section>
  ),
}));

import * as seleccion from "../_components/detalle-seleccion";
import { EnPlazoView } from "../_components/en-plazo-view";
import { useColumnasRecordadas } from "../_hooks/use-columnas-recordadas";
import { COMPLETA, fueraDePlazo, licitacion } from "../_lib/en-plazo/__tests__/fixtures";
import { aplica, COLUMNAS } from "../_lib/en-plazo/catalogo";

const ITEMS = [
  licitacion({
    id_externo: "a",
    titulo: "Soporte SAP",
    tecnologia: "SAP",
    ccaa: "Cataluña",
    importe: 100_000,
    fecha_limite: "2027-01-05",
    fecha_publicacion: "2026-12-30",
    score: 80,
    band: "Caliente",
  }),
  licitacion({
    id_externo: "b",
    titulo: "Redes del campus",
    tecnologia: "SAP,ORACLE",
    ccaa: "Madrid",
    importe: 250_000,
    fecha_limite: "2027-01-12",
    fecha_publicacion: "2026-12-01",
    score: 60,
  }),
  licitacion({
    id_externo: "c",
    titulo: "Licencias de ofimática",
    tecnologia: "MICROSOFT",
    ccaa: "Madrid",
    importe: null,
    fecha_limite: "2027-03-02",
    score: null,
  }),
];

const CERRADAS = [
  licitacion({
    id_externo: "r",
    titulo: "Mantenimiento de Oracle",
    tecnologia: "ORACLE",
    ccaa: "Madrid",
    estado: "RES",
    importe: 50_000,
    fecha_limite: "2026-11-10",
    adjudicatarios: ["Uno, S.L."],
    importe_adjudicado: 40_000,
    baja_real_pct: 20,
    n_ofertas: 1,
    fecha_adjudicacion: "2026-12-10",
  }),
  licitacion({
    id_externo: "s",
    titulo: "Nóminas en SAP",
    tecnologia: "SAP",
    ccaa: "Aragón",
    estado: "ADJ",
    importe: 2_000_000,
    fecha_limite: "2025-06-02",
    adjudicatarios: ["Dos, S.A."],
    importe_adjudicado: 1_900_000,
    n_ofertas: 3,
    fecha_adjudicacion: "2025-09-01",
  }),
];
const [ORACLE, NOMINAS] = CERRADAS.map((item) => item.titulo);

let items = ITEMS;
let enPlazo: () => unknown;
let fuera: () => unknown;
let buscar: () => unknown;
let guardadas: unknown[] = [];
let api: ReturnType<typeof servir>;

function pintar(searchParams = "", qc = crearQueryClientDePrueba()) {
  const onUrlUpdate = vi.fn();
  const Nuqs = withNuqsTestingAdapter({ searchParams, onUrlUpdate, hasMemory: true });
  if (h.conFavoritos) qc.setQueryData(watchlistKeys.items, []);
  render(
    <Nuqs>
      <EnPlazoView />
    </Nuqs>,
    { wrapper: conProveedores(qc) },
  );
  /** Espera a que la query string de la pantalla sea esa: `nuqs` junta los cambios seguidos. */
  const enUrl = (esperada: string) =>
    waitFor(() =>
      expect(decodeURIComponent(String(onUrlUpdate.mock.calls.at(-1)?.[0].searchParams ?? ""))).toBe(esperada),
    );
  /** Cómo entró cada cambio en el historial del navegador: `push` es un paso que «Atrás» deshace. */
  const pasos = () => onUrlUpdate.mock.calls.map(([{ options }]) => options.history as string);
  return Object.assign(enUrl, { pasos });
}

/** Espera a que el titular diga eso, sin contar los nombres de sus botones «×». */
const titular = (texto: RegExp) =>
  waitFor(() =>
    expect(screen.getByRole("heading", { level: 1 }).textContent!.replace(/\s+/g, " ").trim()).toMatch(texto),
  );
const boton = (name: string | RegExp, donde: HTMLElement = document.body) =>
  within(donde).findByRole("button", { name });
const pulsar = async (name: string | RegExp, donde?: HTMLElement) => fireEvent.click(await boton(name, donde));
/** Los títulos de la tabla, de arriba abajo. */
const titulos = () =>
  screen
    .getAllByRole("checkbox", { name: /^Seleccionar / })
    .map((casilla) => casilla.getAttribute("aria-label")!.replace("Seleccionar ", ""))
    .filter((titulo) => !/^(todas las .*|el grupo .*)$/.test(titulo));
const campoDeFiltro = () => screen.getByRole("searchbox", { name: "Filtrar escribiendo" });
const filaDe = (titulo: string) => screen.getByRole("row", { name: new RegExp(titulo) });
const [SAP, REDES, OFIMATICA] = ITEMS.map((item) => item.titulo);

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-12-31T10:00:00+01:00"));
  h.modo = "anclado";
  conPantalla(1280);
  // jsdom no mide: lo que tiene el titular a 1440 px, para que lleve sus filtros.
  Object.defineProperty(HTMLHeadingElement.prototype, "clientWidth", { configurable: true, value: 600 });
  h.seguir.mockReset();
  h.dejar.mockClear();
  h.seguidas = new Set();
  h.conFavoritos = true;
  useDensity.setState(useDensity.getInitialState());
  localStorage.clear();
  items = ITEMS;
  enPlazo = () => ({ items, total: items.length });
  fuera = () => fueraDePlazo(CERRADAS);
  buscar = () => ({ ids: ["b", "c", "s"] });
  guardadas = [];
  api = servir((ruta) => {
    const { pathname, searchParams } = new URL(ruta, "http://x");
    if (pathname.endsWith("/saved-filters")) return { items: guardadas };
    if (pathname.endsWith("/licitaciones/en-plazo")) return enPlazo();
    if (pathname.endsWith("/licitaciones/fuera-de-plazo")) return fuera();
    if (pathname.endsWith("/licitaciones/ids")) return buscar();
    if (pathname.endsWith("/analytics/scoring"))
      return { opportunities: searchParams.getAll("ids").map((id_externo) => ({ id_externo, score: 77 })) };
    if (pathname.endsWith("/meta/filters"))
      return {
        provincia: [
          { nombre: "Huelva", ccaa: "Andalucía" },
          { nombre: "Madrid", ccaa: "Madrid" },
        ],
      };
    if (pathname.endsWith("/etiquetas")) return [{ id: 7, nombre: "Urgente", color: "#dc2626" }];
    const id = /\/licitaciones\/([^/]+)$/.exec(pathname)?.[1];
    return id ? { ...[...ITEMS, ...CERRADAS].find((item) => item.id_externo === id), id_externo: id } : [];
  });
});

describe("EnPlazoView: filtrar", () => {
  it("de entrada están todas, la de mejor Score primero, con una sola petición", async () => {
    pintar();
    await titular(/^3 licitaciones abiertas$/);
    expect(titulos()).toEqual([SAP, REDES, OFIMATICA]);
    expect(pedidas(api, "/licitaciones/")).toEqual(["GET /api/v1/licitaciones/en-plazo?organization_id=3"]);
  });

  it("la URL trae los filtros, y el titular los dice y los quita uno a uno", async () => {
    const enUrl = pintar("?tecnologia=SAP&importe_min=200000");
    await titular(/^1 licitación abierta de SAP .*de 200 mil € o más/);
    expect(titulos()).toEqual([REDES]);

    await pulsar("Quitar «de SAP»", screen.getByRole("heading", { level: 1 }));
    await titular(/^1 licitación abierta de 200 mil € o más/);
    await enUrl("importe_min=200000");
    await pulsar("Quitar todos");
    await titular(/^3 licitaciones abiertas$/);
    await enUrl("");
  });

  it("pulsar un valor de la cabecera lo pone, y pulsar otro lo suma", async () => {
    const enUrl = pintar();
    const cabecera = (await screen.findAllByRole("rowgroup"))[0];
    await pulsar("Madrid, 2 licitaciones", cabecera);
    await titular(/^2 licitaciones abiertas en Madrid/);
    // La cuenta de cada valor no se aplica su propio filtro: dice qué se sumaría.
    await pulsar("Cataluña, 1 licitación", cabecera);
    await enUrl("ccaa=Madrid,Cataluña");
    expect(titulos()).toHaveLength(3);
  });

  it("un valor de una fila pregunta si verlo solo o excluirlo", async () => {
    const enUrl = pintar();
    await titular(/^3 /);
    await pulsar("Cataluña", screen.getByRole("row", { name: /Soporte SAP/ }));
    const menu = await screen.findByRole("dialog", { name: "Filtrar por comunidad" });
    expect(within(menu).getByRole("button", { name: "Ver solo Cataluña" })).toBeInTheDocument();
    await pulsar("Excluir Cataluña", menu);
    await titular(/^2 licitaciones abiertas fuera de Cataluña/);
    await enUrl("sin_ccaa=Cataluña");
    expect(titulos()).toEqual([REDES, OFIMATICA]);
    // Pulsar el valor no abre la ficha de su fila.
    expect(screen.queryByRole("complementary", { name: "Inspector" })).not.toBeInTheDocument();
  });

  it("escrito, dice qué entiende antes de aplicarlo y lo suma a lo que hubiera", async () => {
    const enUrl = pintar("?ccaa=Madrid");
    await titular(/^2 /);
    const campo = screen.getByRole("searchbox", { name: "Filtrar escribiendo" });
    fireEvent.focus(campo);
    expect(await boton("SAP en Madrid de más de 100 mil")).toBeInTheDocument();
    fireEvent.change(campo, { target: { value: "oracle de más de 100 mil" } });
    expect(screen.getByText("Entiendo:", { exact: false }).parentElement).toHaveTextContent(
      "Entiendo: de Oracle, de 100 mil € o más",
    );
    await enUrl("");
    fireEvent.submit(campo);
    await titular(/^1 licitación abierta de Oracle/);
    await enUrl("ccaa=Madrid&tecnologia=ORACLE&importe_min=100000");
    expect(campo).toHaveValue("");
  });

  it("lo que se niega y no entiende lo dice y se queda en el campo; lo demás se aplica", async () => {
    const enUrl = pintar();
    await titular(/^3 /);
    const campo = campoDeFiltro();
    campo.focus();
    fireEvent.change(campo, { target: { value: "sin mantenimiento" } });
    expect(screen.getByText("No entiendo:", { exact: false }).parentElement).toHaveTextContent("«sin mantenimiento»");
    expect(screen.queryByRole("button", { name: /^Filtrar( ·|$)/ })).not.toBeInTheDocument();
    fireEvent.submit(campo);
    expect(campo).toHaveValue("sin mantenimiento");

    fireEvent.change(campo, { target: { value: "Oracle sin mantenimiento" } });
    fireEvent.submit(campo);
    await enUrl("tecnologia=ORACLE");
    await titular(/^1 licitación abierta de Oracle/);
    expect(campo).toHaveValue("sin mantenimiento");
    expect(campo).toHaveFocus();
    expect(screen.getByText("No entiendo:", { exact: false })).toBeInTheDocument();
    expect(pedidas(api, "/licitaciones/ids")).toEqual([]);
  });

  it("«sin importe» deja las que no lo publican", async () => {
    const enUrl = pintar();
    await titular(/^3 /);
    const campo = campoDeFiltro();
    fireEvent.change(campo, { target: { value: "sin importe" } });
    fireEvent.submit(campo);
    await titular(/^1 licitación abierta sin dato de importe/);
    await enUrl("sin_importe=1");
    expect(titulos()).toEqual([OFIMATICA]);
  });

  it("lo que no reconoce lo busca el servidor, de una vez", async () => {
    pintar("?q=campus");
    await titular(/^2 licitaciones abiertas/);
    expect(titulos()).toEqual([REDES, OFIMATICA]);
    expect(pedidas(api, "/licitaciones/ids")).toEqual([
      "GET /api/v1/licitaciones/ids?en_plazo=true&q=campus&organization_id=3",
    ]);
  });

  it("mientras busca no da una cuenta que aún no es la suya", async () => {
    const queCasan = buscar;
    let llega = () => {};
    buscar = () => new Promise((resolve) => (llega = () => resolve(queCasan())));
    pintar();
    await titular(/^3 /);
    const campo = screen.getByRole("searchbox", { name: "Filtrar escribiendo" });
    fireEvent.change(campo, { target: { value: "campus" } });
    fireEvent.submit(campo);
    await titular(/^Buscando licitaciones abiertas que hablan de «campus»/);
    expect(screen.getByText("Buscando…")).toBeInTheDocument();
    expect(screen.queryByText("3 en la lista")).not.toBeInTheDocument();

    buscar = queCasan;
    llega();
    await titular(/^2 licitaciones abiertas que hablan de «campus»/);
    expect(screen.getByText("2 en la lista")).toBeInTheDocument();
  });

  it("mientras busca sobre una lista que estaba vacía no dice que ninguna cumple", async () => {
    buscar = () => new Promise(() => {});
    pintar("?ccaa=Cataluña&tecnologia=MICROSOFT&q=campus");
    await titular(/^Buscando licitaciones abiertas/);
    expect(screen.queryByText("Ninguna licitación abierta cumple todo eso")).not.toBeInTheDocument();
  });

  it("las vistas fijas se suman, y cada una se quita sola", async () => {
    const enUrl = pintar();
    await titular(/^3 /);
    // Con cuántas hay de cada una.
    await pulsar(/^Cierran en 7 días\W+1$/);
    await enUrl("cierre_hasta=2027-01-07");
    await pulsar(/^Score de 75 o más\W+1$/);
    await enUrl("cierre_hasta=2027-01-07&score_min=75");
    expect(await boton(/^Cierran en 7 días/)).toHaveAttribute("aria-pressed", "true");
    expect(await boton(/^Score de 75 o más/)).toHaveAttribute("aria-pressed", "true");
    await pulsar(/^Cierran en 7 días/);
    await enUrl("score_min=75");
  });

  it("las vistas fijas están también en «Mis vistas», para cuando no caben sueltas", async () => {
    const enUrl = pintar("?score_min=75");
    await titular(/^1 /);
    await pulsar("Mis vistas");
    const menu = await screen.findByRole("dialog");
    expect(await boton(/^Score de 75 o más/, menu)).toHaveAttribute("aria-pressed", "true");
    await pulsar(/^Cierran en 7 días/, menu);
    await enUrl("score_min=75&cierre_hasta=2027-01-07");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("CU-36 — «Marcos y SDA» deja en los que se puede entrar, el que más genera arriba", async () => {
    const sda = (id_externo: string, titulo: string, importe: number | null) =>
      licitacion({
        id_externo,
        titulo,
        sistema_contratacion: "sda",
        fecha_limite: null,
        negocio_del_organo: importe ? { contratos: 2, importe } : null,
      });
    items = [...ITEMS, sda("s1", "SDA de redes", null), sda("s2", "SDA de nube", 511_400)];
    const enUrl = pintar();
    await titular(/^5 /);
    await pulsar(/^Marcos y SDA\W+2$/);
    await enUrl("sistema=marco,sda&orden=basados_organo.desc&cols=sistema,basados_organo,cierre,score");
    await waitFor(() => expect(titulos()).toEqual(["SDA de nube", "SDA de redes"]));
    expect(screen.getByRole("row", { name: /SDA de nube/ })).toHaveTextContent(/511\.400\s€2 contratos/);
    expect(screen.getByRole("row", { name: /SDA de redes/ })).toHaveTextContent("Sin dato");
    await pulsar(/^Marcos y SDA/);
    await enUrl("");
  });

  it("el campo completa los nombres, dice cuántas quedarían y se recorre con las flechas", async () => {
    const enUrl = pintar();
    await titular(/^3 /);
    const campo = campoDeFiltro();
    fireEvent.focus(campo);
    fireEvent.change(campo, { target: { value: "sap en mad" } });
    fireEvent.keyDown(campo, { key: "ArrowDown" });
    const propuesta = await boton("MadridComunidad");
    expect(propuesta).toHaveFocus();
    fireEvent.keyDown(propuesta, { key: "ArrowUp" });
    expect(campo).toHaveFocus();
    fireEvent.click(propuesta);
    expect(campo).toHaveValue("sap en Madrid ");
    const aplicar = await boton("Filtrar · 1 licitación");
    aplicar.focus();
    fireEvent.click(aplicar);
    await enUrl("tecnologia=SAP&ccaa=Madrid");
    // El botón se va con el desplegable: el foco no puede quedarse en ninguna parte.
    expect(screen.getByRole("heading", { level: 1 })).toHaveFocus();
  });

  it("lo que se despliega se anuncia, y sus flechas no recorren la tabla de debajo", async () => {
    pintar();
    await titular(/^3 /);
    const campo = campoDeFiltro();
    fireEvent.focus(campo);
    fireEvent.change(campo, { target: { value: "sap en mad" } });
    // «Madrid» comunidad y provincia son lo mismo: una propuesta.
    const anuncio = () => within(screen.getByRole("search")).getByRole("status");
    await waitFor(() => expect(anuncio()).toHaveTextContent(/^1 propuesta/));
    fireEvent.change(campo, { target: { value: "sap en madrid" } });
    await waitFor(() => expect(anuncio()).toHaveTextContent("quedaría 1 licitación"));
    const ultima = await boton("Filtrar · 1 licitación");
    ultima.focus();
    fireEvent.keyDown(ultima, { key: "ArrowDown" });
    expect(ultima).toHaveFocus();
  });

  it("sin Score calculado, la cuenta tampoco lo tiene en cuenta", async () => {
    enPlazo = () => ({
      items: items.map((item) => ({ ...item, score: null })),
      total: 3,
      sin_score: true,
    });
    pintar("?score_min=75");
    await titular(/^3 /);
    fireEvent.focus(campoDeFiltro());
    fireEvent.change(campoDeFiltro(), { target: { value: "madrid" } });
    expect(await boton("Filtrar · 2 licitaciones")).toBeInTheDocument();
  });

  it("vaciar el texto que se corrige lo quita", async () => {
    pintar("?q=campus");
    await titular(/^2 licitaciones abiertas que hablan de «campus»/);
    await pulsar("«campus»", screen.getByRole("heading", { level: 1 }));
    fireEvent.change(campoDeFiltro(), { target: { value: "" } });
    fireEvent.submit(campoDeFiltro());
    await titular(/^3 licitaciones abiertas$/);
  });

  it("el texto buscado se corrige en el campo, sin escribirlo otra vez", async () => {
    pintar("?q=campus");
    await titular(/^2 licitaciones abiertas que hablan de «campus»/);
    await pulsar("«campus»", screen.getByRole("heading", { level: 1 }));
    expect(campoDeFiltro()).toHaveValue("campus");
    expect(campoDeFiltro()).toHaveFocus();
    fireEvent.change(campoDeFiltro(), { target: { value: "redes" } });
    fireEvent.submit(campoDeFiltro());
    await titular(/^2 licitaciones abiertas que hablan de «redes»$/);

    // Corregido a algo que ya no es un texto, el de antes no se queda puesto.
    await pulsar("«redes»", screen.getByRole("heading", { level: 1 }));
    fireEvent.change(campoDeFiltro(), { target: { value: "cataluña" } });
    fireEvent.submit(campoDeFiltro());
    await titular(/^1 licitación abierta en Cataluña$/);
  });

  it("al elegir una provincia dice cuántas no la publican, y las incluye", async () => {
    items = [
      licitacion({ id_externo: "p", ccaa: "Cataluña", provincia: "Barcelona" }),
      licitacion({ id_externo: "s", ccaa: "Cataluña", provincia: null }),
    ];
    const enUrl = pintar("?ccaa=Cataluña&provincia=Barcelona");
    await titular(/^1 licitación abierta en Cataluña .*solo en Barcelona/);
    expect(screen.getByText("1 licitación de Cataluña no dice su provincia")).toBeInTheDocument();
    await pulsar("Incluirla");
    await titular(/^2 licitaciones abiertas/);
    await enUrl("ccaa=Cataluña&provincia=Barcelona&vacios=provincia");
    expect(screen.queryByText(/no dice su provincia/)).not.toBeInTheDocument();
  });

  it("«Atrás» deshace los filtros, no el orden, y varios seguidos son un solo paso", async () => {
    const enUrl = pintar();
    await titular(/^3 /);
    await pulsar("Importe");
    await enUrl("orden=importe.desc");
    await pulsar(/^Cierran en 7 días/);
    await enUrl("orden=importe.desc&cierre_hasta=2027-01-07");
    await pulsar(/^Score de 75/);
    await enUrl("orden=importe.desc&cierre_hasta=2027-01-07&score_min=75");
    expect(enUrl.pasos()).toEqual(["replace", "push", "replace"]);
    // Ni deshacer, ni lo que se filtra tras volver, se juntan con lo de antes.
    await pulsar("Deshacer");
    await enUrl("orden=importe.desc&cierre_hasta=2027-01-07");
    act(() => window.dispatchEvent(new PopStateEvent("popstate")));
    await pulsar(/^Score de 75/);
    await enUrl("orden=importe.desc&cierre_hasta=2027-01-07&score_min=75");
    expect(enUrl.pasos().slice(3)).toEqual(["push", "push"]);
  });

  it("deshacer un orden tampoco deja paso en el historial", async () => {
    const enUrl = pintar();
    await titular(/^3 /);
    await pulsar("Importe");
    await enUrl("orden=importe.desc");
    await pulsar("Deshacer");
    await enUrl("");
    expect(enUrl.pasos()).toEqual(["replace", "replace"]);
  });

  it("Ctrl+Z deshace y Ctrl+Mayús+Z rehace, salvo mientras se escribe", async () => {
    const enUrl = pintar();
    await titular(/^3 /);
    await pulsar(/^Cierran en 7 días/);
    await titular(/^1 /);
    fireEvent.keyDown(campoDeFiltro(), { key: "z", ctrlKey: true });
    await enUrl("cierre_hasta=2027-01-07");
    fireEvent.keyDown(document.body, { key: "z", ctrlKey: true });
    await titular(/^3 /);
    fireEvent.keyDown(document.body, { key: "Z", ctrlKey: true, shiftKey: true });
    await titular(/^1 /);
  });

  it("con muchos filtros el titular enseña los primeros y dice cuántos más hay", async () => {
    pintar(
      "?tecnologia=SAP,ORACLE,MICROSOFT&ccaa=Madrid,Cataluña,Aragón&procedimiento=1,2,3&importe_min=1000&importe_max=900000&cierre_hasta=2027-03-01&score_max=99&q=campus",
    );
    await titular(/^\d+ licitaci.* y \d más$/);
    const h1 = screen.getByRole("heading", { level: 1 });
    expect(h1).not.toHaveTextContent("«campus»");
    await pulsar(/^y \d más$/, h1);
    expect(await boton("Ver menos", h1)).toHaveAttribute("aria-expanded", "true");
    expect(h1).toHaveTextContent("«campus»");
  });

  it("cuando salen las vistas al lado, el titular se recorta a la vez y no un instante después", async () => {
    Object.defineProperty(HTMLHeadingElement.prototype, "clientWidth", {
      configurable: true,
      // Esta vista no sale hasta que se sabe qué Score hay.
      get: () => (screen.queryByRole("button", { name: /^Score de [567][05] o más/ }) ? 300 : 2000),
    });
    pintar("?tecnologia=SAP&ccaa=Madrid&importe_min=1000&score_min=1&cierre_hasta=2099-01-01");
    // El `ResizeObserver` de estas pruebas no avisa: el recorte sale del mismo pintado.
    await titular(/^\d+ licitaci.* y \d más$/);
  });

  it("arrastrando sobre el reparto se ve el resultado antes de soltar; pulsar un tramo se queda con él", async () => {
    const enUrl = pintar();
    await titular(/^3 /);
    const score = screen.getByRole("group", { name: "Score: sin acotar" });
    // jsdom no mide: cien píxeles, y la posición es el porcentaje.
    vi.spyOn(score, "getBoundingClientRect").mockReturnValue({ left: 0, width: 100 } as DOMRect);
    // Solo captura punteros de verdad.
    vi.spyOn(score, "setPointerCapture").mockImplementation(() => undefined);
    fireEvent.pointerDown(score, { button: 0, clientX: 62 });
    fireEvent.pointerMove(score, { clientX: 99 });
    await titular(/^1 licitación abierta con Score de 80 o más/);
    await enUrl("");
    fireEvent.pointerUp(score);
    await enUrl("score_min=80");

    // Cancelar el gesto (el dedo que acaba desplazando la página) deja lo que había.
    fireEvent.pointerDown(score, { button: 0, clientX: 30 });
    await titular(/^0 licitaciones abiertas con Score/);
    fireEvent.pointerCancel(score);
    await titular(/^1 licitación abierta con Score de 80 o más/);
  });

  it("el tramo se acota también con el teclado, y se deshace y se rehace", async () => {
    const enUrl = pintar();
    await titular(/^3 /);
    expect(await boton("Deshacer")).toBeDisabled();
    const desde = screen.getByRole("slider", { name: "Score, desde" });
    fireEvent.keyDown(desde, { key: "End" });
    await enUrl("score_min=95");

    await pulsar("Deshacer");
    await titular(/^3 licitaciones abiertas$/);
    await enUrl("");
    await pulsar("Rehacer");
    await enUrl("score_min=95");
    expect(await boton("Rehacer")).toBeDisabled();
  });

  describe("arrastrar sobre el reparto del importe", () => {
    /** En la cabecera, con el dibujo a 510 px: 30 por tramo. */
    async function reparto(tramo: string, enMenu = false) {
      const enUrl = pintar(tramo);
      await titular(/licitaci/);
      if (enMenu) await pulsar("Menú de Importe");
      const donde = enMenu ? await screen.findByRole("dialog", { name: "Columna Importe" }) : document.body;
      const dibujo = within(donde).getByRole("group", { name: /^Importe: / });
      vi.spyOn(dibujo, "getBoundingClientRect").mockReturnValue({ left: 0, width: 510 } as DOMRect);
      vi.spyOn(dibujo, "setPointerCapture").mockImplementation(() => undefined);
      const x = (cual: "desde" | "hasta") =>
        Number.parseFloat(
          within(dibujo)
            .getByRole("slider", { name: `Importe, ${cual}` })
            .getAttribute("x")!,
        ) * 5.1;
      const arrastra = (desde: number, ...hasta: number[]) => {
        fireEvent.pointerDown(dibujo, { button: 0, clientX: desde });
        for (const clientX of hasta) fireEvent.pointerMove(dibujo, { clientX });
        fireEvent.pointerUp(dibujo);
      };
      return { enUrl, x, arrastra };
    }
    const sinCambios = async () => expect(await boton("Deshacer")).toBeDisabled();

    it("un extremo se mueve igual cogido por dentro o por fuera, y no redondea el otro", async () => {
      const { enUrl, x, arrastra } = await reparto("?importe_min=60000&importe_max=333333");
      arrastra(x("hasta") + 3, x("hasta") + 15);
      await enUrl("importe_min=60000&importe_max=999999.99");
      arrastra(x("desde") - 3, x("desde") - 15);
      await enUrl("importe_min=20000&importe_max=999999.99");
      arrastra(x("hasta") - 3, x("hasta") + 15);
      await enUrl("importe_min=20000&importe_max=1999999.99");
    });

    it.each([-3, 3])("cogerlo a %i px y soltarlo no cambia nada, aunque tiemble el pulso", async (px) => {
      const { x, arrastra } = await reparto("?importe_min=60000&importe_max=333333");
      arrastra(x("hasta") + px);
      arrastra(x("hasta") + px, x("hasta") + px + 3, x("hasta") + px - 3);
      await sinCambios();
      // Llevarlo a otro tramo y devolverlo tampoco.
      arrastra(x("hasta") - 3, x("hasta") + 15, x("hasta") - 3);
      await sinCambios();
    });

    it("sin filtro, los extremos también se cogen: pulsarlos no hace nada y arrastrarlos acota desde su lado", async () => {
      const { enUrl, x, arrastra } = await reparto("");
      arrastra(x("desde") + 3);
      arrastra(x("hasta") - 3);
      await sinCambios();
      arrastra(x("desde") + 3, x("desde") + 45);
      await enUrl("importe_min=2000");
      await pulsar("Deshacer");
      await enUrl("");
      arrastra(x("hasta") - 3, x("hasta") - 45);
      await enUrl("importe_max=199999999.99");
      await pulsar("Deshacer");
      await enUrl("");
      // Junto al extremo pero fuera de su dibujo, pulsar es pulsar el tramo.
      arrastra(x("desde") + 8);
      await enUrl("importe_max=1999.99");
    });

    it("en el menú, el dedo los coge desde más lejos; si no se mueve, se queda con el tramo", async () => {
      const { enUrl, x, arrastra } = await reparto("", true);
      // Moverlo sin salir de su tramo no lo cambia, ni elige el tramo.
      arrastra(x("desde") + 18, x("desde") + 6);
      await sinCambios();
      arrastra(x("desde") + 18, x("desde") + 45);
      await enUrl("importe_min=2000");
      await pulsar("Deshacer");
      await enUrl("");
      arrastra(x("desde") + 18);
      await enUrl("importe_max=1999.99");
    });

    it("con un solo tramo, pulsar su extremo no hace nada y pulsar el tramo lo quita", async () => {
      const { enUrl, x, arrastra } = await reparto("?importe_min=60000&importe_max=99000");
      arrastra(x("hasta") - 3);
      arrastra(x("hasta") + 3);
      await sinCambios();
      arrastra((x("desde") + x("hasta")) / 2);
      await enUrl("");
      expect(await boton("Deshacer")).toBeEnabled();
    });
  });

  it("un cierre anterior a hoy se avisa y no se aplica: saldría de la lista en plazo", async () => {
    const enUrl = pintar();
    await titular(/^3 /);
    await pulsar("Menú de Cierre");
    const menu = await screen.findByRole("dialog", { name: "Columna Cierre" });
    const hasta = within(menu).getByLabelText("Hasta");
    fireEvent.change(hasta, { target: { value: "2026-12-01" } });
    fireEvent.keyDown(hasta, { key: "Enter" });
    expect(hasta).toBeInvalid();
    expect(hasta).toHaveAccessibleDescription("Ese día ya pasó");
    await titular(/^3 licitaciones abiertas$/);

    fireEvent.change(hasta, { target: { value: "2027-01-05" } });
    fireEvent.keyDown(hasta, { key: "Enter" });
    expect(hasta).toBeValid();
    await enUrl("cierre_hasta=2027-01-05");
  });

  it("el importe se escribe como se dice, y lo que no se entiende no borra el filtro", async () => {
    const enUrl = pintar("?importe_min=200000");
    await titular(/^1 /);
    await pulsar("Menú de Importe, con filtro");
    const menu = await screen.findByRole("dialog", { name: "Columna Importe" });
    const desde = within(menu).getByLabelText("Desde");
    fireEvent.change(desde, { target: { value: "mucho" } });
    expect(desde).not.toHaveAccessibleDescription();
    fireEvent.blur(desde);
    expect(desde).toBeInvalid();
    expect(desde).toHaveAccessibleDescription("Escribe 100000 o 100 mil");
    expect(desde).toHaveValue("mucho");
    await titular(/^1 /);

    fireEvent.change(desde, { target: { value: "100 mil" } });
    expect(desde).toBeValid();
    expect(desde).not.toHaveAccessibleDescription();
    fireEvent.blur(desde);
    await enUrl("importe_min=100000");

    fireEvent.change(desde, { target: { value: "" } });
    fireEvent.blur(desde);
    await enUrl("");
  });

  it("cerrar el menú aplica lo que se acaba de escribir", async () => {
    const enUrl = pintar();
    await titular(/^3 /);
    await pulsar("Menú de Importe");
    const menu = await screen.findByRole("dialog", { name: "Columna Importe" });
    fireEvent.change(within(menu).getByLabelText("Desde"), { target: { value: "200.000" } });
    fireEvent.keyDown(menu, { key: "Escape" });
    await enUrl("importe_min=200000");
  });
});

describe("EnPlazoView: ordenar, agrupar y columnas", () => {
  it("cada clic en la cabecera cambia el orden, y con Mayúsculas se suma otra columna", async () => {
    const enUrl = pintar();
    await titular(/^3 /);
    const importe = await boton("Importe");
    fireEvent.click(importe);
    expect(titulos()).toEqual([REDES, SAP, OFIMATICA]);
    expect(screen.getByRole("columnheader", { name: /Importe/ })).toHaveAttribute("aria-sort", "descending");
    fireEvent.click(importe);
    // Sin importe, al final en los dos sentidos.
    expect(titulos()).toEqual([SAP, REDES, OFIMATICA]);
    fireEvent.click(await boton("Comunidad"), { shiftKey: true });
    await enUrl("orden=importe,ccaa");
  });

  it("el menú de una columna ordena, agrupa y la oculta", async () => {
    const enUrl = pintar();
    await titular(/^3 /);
    await pulsar("Menú de Comunidad");
    const menu = await screen.findByRole("dialog", { name: "Columna Comunidad" });
    await pulsar("De la A a la Z", menu);
    await enUrl("orden=ccaa");
    await pulsar("Agrupar por comunidad", menu);
    await pulsar("Ocultar la columna", menu);
    await enUrl("orden=ccaa&grupo=ccaa&cols=tecnologia,importe,cierre,score");
    expect(screen.queryByRole("columnheader", { name: /Comunidad/ })).not.toBeInTheDocument();
  });

  it.each([
    ["las de entrada que no caben no salen, y el menú lo dice", "", ["Tecnología", "Comunidad"]],
    ["la que ordena se queda y suelta otra", "?orden=ccaa", ["Tecnología", "Score"]],
    ["con todas no hay más columnas que en plazo", "?plazo=todas", ["Tecnología", "Estado"]],
    [
      "si no caben todas las que ordenan, se queda la primera",
      "?plazo=cerradas&orden=adjudicado.desc,cierre.desc,importe.desc",
      ["Tecnología", "Importe", "Adjudicatario"],
    ],
    [
      "de las de «Marcos y SDA» se quedan la cifra, el cierre y el Score",
      "?orden=basados_organo.desc&cols=sistema,basados_organo,cierre,score",
      ["Acuerdo marco o SDA"],
    ],
    [
      "con contratos enlazados, la primera cifra que ordena, el cierre y el Score",
      "?orden=basados.desc,basados_organo.desc&cols=sistema,basados,basados_organo,cierre,score",
      ["Acuerdo marco o SDA", "Basados del órgano"],
    ],
    [
      "ordenadas por el cierre, la cifra sigue ahí",
      "?orden=cierre&cols=sistema,basados_organo,cierre,score",
      ["Acuerdo marco o SDA"],
    ],
    ["elegidas a mano salen todas", "?cols=score,ccaa,importe,cierre,tecnologia", []],
  ])("en una tableta, %s", async (_caso, url, fuera) => {
    pintar(url);
    await titular(/^\d /);
    const ocultas = screen
      .getAllByRole("columnheader")
      .filter((cabecera) => cabecera.classList.contains("max-lg:hidden"));
    expect(ocultas.map((cabecera) => cabecera.textContent)).toEqual(fuera.map((n) => expect.stringContaining(n)));
    await pulsar("Columnas");
    expect(screen.queryAllByText("No cabe aquí")).toHaveLength(fuera.length);
  });

  it("todas las columnas se pueden enseñar, y dicen su dato o qué falta", async () => {
    items = [COMPLETA, ITEMS[2]];
    enPlazo = () => ({ items, grupos_cpv: [{ codigo: "722", nombre: "Servicios de programación" }] });
    pintar(`?cols=${COLUMNAS.join()}`);
    await titular(/^2 /);
    const celdas = (titulo: string) =>
      within(filaDe(titulo))
        .getAllByRole("cell")
        .slice(2)
        .map((celda) => celda.textContent!.replace(/\s/g, " "));
    const leido = Object.fromEntries(COLUMNAS.map((columna, i) => [columna, celdas(COMPLETA.titulo)[i]]));
    expect(leido).toMatchObject({
      cpv: "722 Servicios de programación",
      con_iva: "121.000 €",
      baja: "2 a 18%",
      ministerio: "Hacienda",
      sector: "Sanidad",
      sistema: "Sistema dinámico de adquisición",
      lotes: "3 lotes",
      precio: "60%",
      garantia: "5%",
      certificaciones: "ENSyISO 27001y 1 más",
      pliegos: "Leídos",
      duracion: "24 meses",
      prorroga: "Prorrogable",
      fondos: "Con fondos europeos",
    });
    const falta = Object.fromEntries(COLUMNAS.map((columna, i) => [columna, celdas(OFIMATICA)[i]]));
    expect(falta).toMatchObject({
      importe: "Sin importe",
      lotes: "Sin lotes",
      inicio: "Sin fecha",
      duracion: "Sin dato",
      prorroga: "Sin dato de prórroga",
      fondos: "Sin dato de fondos europeos",
      certificaciones: "Sin pliego leído",
    });
  });

  it("la baja estimada se lee en intervalo, se ordena y se filtra por su valor central, y su menú lo dice", async () => {
    items = [
      licitacion({ id_externo: "a", titulo: "Ancha", baja_esperada_pct: 8.4, baja_desde_pct: 0, baja_hasta_pct: 40 }),
      licitacion({ id_externo: "b", titulo: "Corta", baja_esperada_pct: 12.3, baja_desde_pct: 4, baja_hasta_pct: 20 }),
      // La versión del modelo que la escribió sí vale para una cifra.
      licitacion({ id_externo: "c", titulo: "Suelta", baja_esperada_pct: 9.1 }),
    ];
    pintar("?cols=baja&orden=baja&baja_min=8.5");
    await titular(/^2 licitaciones abiertas con baja estimada central de 8,5% o más/);
    expect(titulos()).toEqual(["Suelta", "Corta"]);
    expect(filaDe("Corta")).toHaveTextContent("4 a 20%");
    expect(filaDe("Corta")).not.toHaveTextContent("12,3");
    expect(filaDe("Suelta")).toHaveTextContent("9,1%");

    await pulsar(/^Menú de Baja estimada/);
    expect(await screen.findByRole("dialog", { name: "Columna Baja estimada" })).toHaveTextContent(
      "Se ordena y se filtra por su valor central.",
    );
  });

  it("«Añadir filtro» encuentra por su nombre o su familia lo que no está en la tabla", async () => {
    items = [...ITEMS, COMPLETA];
    const enUrl = pintar();
    await titular(/^4 /);
    await pulsar("Añadir filtro");
    const menu = await screen.findByRole("dialog", { name: "Añadir filtro" });
    const buscar = within(menu).getByRole("searchbox", { name: "Buscar un filtro" });
    fireEvent.change(buscar, { target: { value: "dinero" } });
    expect(
      within(menu)
        .getAllByRole("button")
        .map((opcion) => opcion.textContent),
    ).toEqual(["Importe", "Importe con IVA", "Valor estimado", "Baja estimada"]);
    fireEvent.change(buscar, { target: { value: "duracion" } });
    await pulsar("Duración", menu);
    await pulsar("2 años o más", menu);
    await titular(/^1 licitación abierta que dura 24 meses o más$/);
    // Acotar quita las que no traen el dato; se pueden conservar.
    fireEvent.click(within(menu).getByRole("checkbox", { name: "Incluir también 3 sin dato" }));
    await titular(/^4 licitaciones abiertas que duran 24 meses o más, o sin dato$/);
    await enUrl("duracion_min=24&sin_duracion=1");
  });

  it("del menú «Columnas» se saca cualquiera, buscándola", async () => {
    const enUrl = pintar();
    await titular(/^3 /);
    await pulsar("Columnas");
    const menu = await screen.findByRole("dialog", { name: "Columnas" });
    const buscar = within(menu).getByRole("searchbox", { name: "Buscar una columna" });
    fireEvent.change(buscar, { target: { value: "cpv" } });
    fireEvent.click(within(menu).getByRole("checkbox", { name: "Grupo CPV" }));
    await enUrl("cols=tecnologia,ccaa,importe,cierre,score,cpv");
    expect(screen.getByRole("columnheader", { name: /Grupo CPV/ })).toBeInTheDocument();
    // Ya no está entre las que faltan: seguir buscándola diría que no existe.
    expect(buscar).toHaveValue("");
    expect(buscar).toHaveFocus();
    // Sin haber buscado también: la casilla se va con el foco dentro.
    const portal = within(menu).getByRole("checkbox", { name: "Portal" });
    portal.focus();
    fireEvent.click(portal);
    await enUrl("cols=tecnologia,ccaa,importe,cierre,score,cpv,portal");
    expect(buscar).toHaveFocus();
  });

  it("lo que es una cifra se ordena de menor a mayor, también la garantía", async () => {
    pintar("?cols=garantia,organo");
    await titular(/^3 /);
    await pulsar("Menú de Garantía definitiva");
    expect(
      await boton("De menor a mayor", await screen.findByRole("dialog", { name: "Columna Garantía definitiva" })),
    ).toBeInTheDocument();
  });

  it("la tecnología estimada se distingue de la que nombra el anuncio, y filtra por la suya", async () => {
    items = [...ITEMS, licitacion({ id_externo: "e", titulo: "Nóminas", ml_tech_principal: "SAP" })];
    const enUrl = pintar();
    await titular(/^4 /);
    fireEvent.click(within(filaDe("Nóminas")).getByRole("button", { name: /^SAP\s*\(estimada\)$/ }));
    await pulsar("Ver solo SAP");
    await enUrl("estimada=SAP");
    await titular(/^1 licitación abierta que parece de SAP$/);
  });

  it("cambiar el sentido de una columna desde su menú conserva las demás y su puesto", async () => {
    const enUrl = pintar("?orden=importe.desc,cierre");
    await titular(/^3 /);
    await pulsar("Menú de Importe");
    await pulsar("De menor a mayor", await screen.findByRole("dialog", { name: "Columna Importe" }));
    await enUrl("orden=importe,cierre");
  });

  it("agrupada, solo se abre el primer grupo y los demás se despliegan", async () => {
    pintar("?grupo=ccaa");
    const madrid = await boton(/^Madrid2 licitaciones/);
    expect(madrid).toHaveAttribute("aria-expanded", "true");
    expect(titulos()).toEqual([REDES, OFIMATICA]);
    const cataluna = await boton(/^Cataluña1 licitación.*100\smil\s€.*primer cierre 5 ene.*1 caliente/);
    expect(cataluna).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(cataluna);
    expect(titulos()).toEqual([REDES, OFIMATICA, SAP]);
    fireEvent.click(madrid);
    expect(titulos()).toEqual([SAP]);
  });

  it("desde su encabezado, un grupo se marca entero o se deja solo en la lista", async () => {
    const enUrl = pintar("?grupo=ccaa");
    fireEvent.click(await screen.findByRole("checkbox", { name: "Seleccionar el grupo Madrid" }));
    expect(screen.getByText("2 seleccionadas")).toBeInTheDocument();
    await pulsar("Ver solo Cataluña");
    await enUrl("grupo=ccaa&ccaa=Cataluña");
    expect(titulos()).toEqual([SAP]);
  });

  it("no ofrece «Ver solo» cuando los filtros ya son ese grupo", async () => {
    // «Redes del campus» es también de Oracle: con SAP puesto siguen saliendo los dos grupos.
    pintar("?grupo=tecnologia&tecnologia=SAP");
    expect(await boton("Ver solo Oracle")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Ver solo SAP" })).not.toBeInTheDocument();
  });

  it("los grupos se pliegan y se despliegan todos a la vez", async () => {
    pintar("?grupo=ccaa");
    await titular(/^3 /);
    await pulsar("Por comunidad");
    await pulsar("Desplegar todos");
    expect(titulos()).toHaveLength(3);
    if (!screen.queryByRole("button", { name: "Plegar todos" })) await pulsar("Por comunidad");
    await pulsar("Plegar todos");
    expect(titulos()).toEqual([]);
  });

  it("los repartos de la cabecera se pueden quitar, y se recuerda", async () => {
    pintar();
    await titular(/^3 /);
    await pulsar("Columnas");
    fireEvent.click(await screen.findByRole("switch", { name: "Repartos en la cabecera" }));
    expect(screen.queryByRole("group", { name: "Score: sin acotar" })).not.toBeInTheDocument();
    expect(localStorage.getItem("lsap:v1:repartos")).toBe("false");
  });

  describe("las columnas elegidas", () => {
    const columnas = () =>
      screen
        .getAllByRole("columnheader")
        .slice(2)
        .map((cabecera) =>
          within(cabecera)
            .getByRole("button", { name: /^Menú de / })
            .getAttribute("aria-label"),
        );
    const ocultar = async (columna: string) => {
      await pulsar(`Menú de ${columna}`);
      await pulsar("Ocultar la columna");
      await waitFor(() => expect(columnas()).not.toContain(`Menú de ${columna}`));
    };
    /** Salir y volver a entrar, con el navegador de siempre. */
    const volverAEntrar = (url = "") => {
      cleanup();
      useColumnasRecordadas.setState({}, true);
      return pintar(url);
    };
    const SIN_TECNOLOGIA = ["Comunidad", "Importe", "Cierre", "Score"].map((nombre) => `Menú de ${nombre}`);

    it("siguen ahí al volver a entrar, sin tocar la dirección, y se olvidan con «Volver a las de siempre»", async () => {
      pintar();
      await titular(/^3 /);
      await ocultar("Tecnología");
      const enUrl = volverAEntrar();
      await titular(/^3 /);
      expect(columnas()).toEqual(SIN_TECNOLOGIA);
      expect(enUrl.pasos()).toEqual([]);
      await pulsar("Columnas");
      await pulsar("Volver a las de siempre");
      await waitFor(() => expect(columnas()).toHaveLength(5));
      volverAEntrar();
      await titular(/^3 /);
      expect(columnas()).toHaveLength(5);
    });

    it("no pasan de las abiertas a las cerradas, ni mandan sobre las de un enlace", async () => {
      pintar();
      await titular(/^3 /);
      await ocultar("Tecnología");
      const plazos = screen.getAllByRole("group", { name: "Qué licitaciones se ven" })[0];
      await pulsar("Cerradas", plazos);
      await titular(/^2 licitaciones cerradas/);
      expect(columnas()).toContain("Menú de Tecnología");
      await pulsar("Abiertas", plazos);
      await titular(/^3 /);
      expect(columnas()).toEqual(SIN_TECNOLOGIA);
      volverAEntrar("?cols=organo");
      await titular(/^3 /);
      expect(columnas()).toEqual(["Menú de Órgano"]);
    });

    it("deshacer que se quitó una también lo olvida", async () => {
      pintar();
      await titular(/^3 /);
      await ocultar("Tecnología");
      await pulsar("Deshacer");
      await waitFor(() => expect(columnas()).toHaveLength(5));
      volverAEntrar();
      await titular(/^3 /);
      expect(columnas()).toHaveLength(5);
    });

    it("retocar las de un enlace no borra las propias", async () => {
      pintar();
      await titular(/^3 /);
      await ocultar("Tecnología");
      volverAEntrar("?cols=organo,importe");
      await titular(/^3 /);
      await ocultar("Importe");
      expect(columnas()).toEqual(["Menú de Órgano"]);
      volverAEntrar();
      await titular(/^3 /);
      expect(columnas()).toEqual(SIN_TECNOLOGIA);
    });

    it("retocar las de una vista guardada tampoco, aunque traiga unas que fueron las propias", async () => {
      guardadas = [{ id: 1, name: "De SAP", filters_json: JSON.stringify({ consulta: "tecnologia=SAP" }) }];
      pintar();
      await titular(/^3 /);
      await ocultar("Tecnología");
      await pulsar("Mis vistas");
      await pulsar("De SAP");
      await titular(/^2 /);
      await waitFor(() => expect(columnas()).toHaveLength(5));
      await ocultar("Comunidad");
      volverAEntrar();
      await titular(/^3 /);
      expect(columnas()).toEqual(SIN_TECNOLOGIA);
    });

    it("deshacer no deja recordadas las de un enlace", async () => {
      pintar("?cols=organo");
      await titular(/^3 /);
      await pulsar("Columnas");
      await pulsar("Volver a las de siempre");
      await waitFor(() => expect(columnas()).toHaveLength(5));
      await pulsar("Deshacer");
      await waitFor(() => expect(columnas()).toEqual(["Menú de Órgano"]));
      volverAEntrar();
      await titular(/^3 /);
      expect(columnas()).toHaveLength(5);
    });

    it.each([
      ["una que ya no existe", "ccaa,ya_no_existe,importe", ["Comunidad"]],
      [
        "las que hoy son de entrada",
        "tecnologia,ccaa,importe,cierre,score",
        ["Tecnología", "Comunidad", "Cierre", "Score"],
      ],
    ])("se siguen recordando aunque las guardadas traigan %s", async (_caso, abiertas, quedan) => {
      localStorage.setItem("lsap:v1:columnas", JSON.stringify({ abiertas }));
      pintar();
      await titular(/^3 /);
      await ocultar("Importe");
      volverAEntrar();
      await titular(/^3 /);
      expect(columnas()).toEqual(quedan.map((nombre) => `Menú de ${nombre}`));
    });

    it("«Marcos y SDA» no las borra, y al quitarla vuelven", async () => {
      items = [...ITEMS, licitacion({ id_externo: "s1", titulo: "SDA de nube", sistema_contratacion: "sda" })];
      pintar();
      await titular(/^4 /);
      await ocultar("Tecnología");
      await pulsar(/^Marcos y SDA/);
      await waitFor(() => expect(columnas()).toContain("Menú de Basados del órgano"));
      await pulsar(/^Marcos y SDA/);
      await waitFor(() => expect(columnas()).toEqual(SIN_TECNOLOGIA));
      volverAEntrar();
      await titular(/^4 /);
      expect(columnas()).toEqual(SIN_TECNOLOGIA);
    });
  });

  it("la fila con el foco es la del cursor, y otro orden empieza arriba y por la primera", async () => {
    pintar();
    await titular(/^3 /);
    const caja = screen.getByRole("table").closest('[class*="overflow-auto"]')!;
    const delCursor = () => document.querySelector('[data-detalle-row="cursor"]');
    fireEvent.focus(filaDe("Licencias"));
    expect(delCursor()).toBe(filaDe("Licencias"));
    fireEvent.scroll(caja, { target: { scrollTop: 640 } });
    await pulsar("Importe");
    expect(delCursor()).toBe(filaDe("Redes"));
    expect(caja.scrollTop).toBe(0);
  });

  it("quitar una columna no devuelve la lista arriba", async () => {
    pintar();
    await titular(/^3 /);
    const caja = screen.getByRole("table").closest('[class*="overflow-auto"]')!;
    fireEvent.scroll(caja, { target: { scrollTop: 640 } });
    await pulsar("Menú de Tecnología");
    await pulsar("Ocultar la columna");
    await waitFor(() => expect(screen.queryByRole("columnheader", { name: /Tecnología/ })).not.toBeInTheDocument());
    expect(caja.scrollTop).toBe(640);
  });

  it("en el borde de la lista la tecla también lleva el foco, y al deshacer el foco sigue al cursor", async () => {
    pintar();
    await titular(/^3 /);
    await pulsar("Importe");
    const acercar = vi.spyOn(Element.prototype, "scrollIntoView");
    fireEvent.keyDown(document.body, { key: "k" });
    expect(filaDe("Redes")).toHaveFocus();
    expect(acercar.mock.contexts).toEqual([filaDe("Redes")]);
    fireEvent.keyDown(filaDe("Redes"), { key: "z", ctrlKey: true });
    await waitFor(() => expect(filaDe("Soporte SAP")).toHaveFocus());
  });

  it("J lleva el foco a la fila, e Intro abre esa y no otra", async () => {
    pintar();
    await titular(/^3 /);
    fireEvent.keyDown(document.body, { key: "j" });
    expect(filaDe("Redes")).toHaveFocus();
    fireEvent.keyDown(filaDe("Redes"), { key: "Enter" });
    expect(await screen.findByRole("complementary", { name: "Inspector" })).toHaveTextContent(REDES);
  });

  it("del principio de la página se salta a la primera fila", async () => {
    pintar();
    await titular(/^3 /);
    await pulsar("Saltar a la lista");
    expect(filaDe("Soporte SAP")).toHaveFocus();
  });

  it("un grupo largo enseña sus primeras y se pide entero", async () => {
    items = Array.from({ length: 9 }, (_, i) => licitacion({ id_externo: `l${i}`, ccaa: "Madrid" }));
    pintar("?grupo=ccaa");
    await titular(/^9 /);
    expect(titulos()).toHaveLength(5);
    await pulsar("Ver las 9");
    expect(titulos()).toHaveLength(9);
    // El botón ya no está: el foco, a la primera de las nuevas.
    expect(screen.getAllByRole("row").filter((fila) => fila.tabIndex === 0)[5]).toHaveFocus();
  });

  it("pedir más lo dice, y lleva el foco al primer grupo nuevo", async () => {
    items = Array.from({ length: 52 }, (_, i) =>
      licitacion({ id_externo: `l${i}`, organo_contratacion: `Órgano ${String(i).padStart(2, "0")}` }),
    );
    render(<LiveRegion />);
    pintar("?grupo=organo");
    await titular(/^52 /);
    await pulsar("Ver 2 grupos más");
    expect(screen.getAllByRole("button", { expanded: false, name: /^Órgano \d\d/ }).at(-2)).toHaveFocus();
    expect(screen.getByText("2 grupos más en la lista")).toBeInTheDocument();
  });

  it("de cincuenta en cincuenta, y otra vista empieza por la primera página", async () => {
    items = Array.from({ length: 120 }, (_, i) => licitacion({ id_externo: `l${i}`, score: 120 - i }));
    pintar();
    await titular(/^120 /);
    expect(screen.getByText("Las 50 primeras de 120")).toBeInTheDocument();
    await pulsar("Ver 50 más");
    expect(titulos()).toHaveLength(100);
    await pulsar("Ver 20 más");
    expect(screen.getByText("120 en la lista")).toBeInTheDocument();
    await pulsar("Score");
    expect(titulos()).toHaveLength(50);
  });
});

describe("EnPlazoView: fichas, selección y exportar", () => {
  it("pulsar la fila abre su ficha al lado, y la tabla se queda con lo que cabe", async () => {
    pintar();
    await titular(/^3 /);
    fireEvent.click(screen.getByRole("row", { name: /Redes del campus/ }));
    expect(await screen.findByRole("complementary", { name: "Inspector" })).toHaveTextContent(REDES);
    expect(screen.queryByRole("columnheader", { name: /Tecnología/ })).not.toBeInTheDocument();
    await pulsar("Columnas");
    const menu = await screen.findByRole("dialog", { name: "Columnas" });
    expect(menu).toHaveTextContent("Con la ficha al lado no caben todas. Al cerrarla vuelven.");
    expect(within(menu).getAllByText("No cabe aquí")).toHaveLength(2);
    await pulsar("cerrar inspector");
    expect(await screen.findByRole("columnheader", { name: /Tecnología/ })).toBeInTheDocument();
  });

  it.each([
    ["las de entrada, tres", "", 1280, ["Importe", "Cierre", "Score"]],
    ["la que ordena se queda", "?orden=ccaa", 1280, ["Comunidad", "Importe"]],
    [
      "las puestas a mano, antes que las de siempre",
      "?cols=lotes,tecnologia,importe,cierre,score",
      1280,
      ["Lotes", "Importe", "Score"],
    ],
    ["en una pantalla ancha, una más", "", 1920, ["Tecnología", "Importe", "Cierre", "Score"]],
    ["sin ninguna elegida, ninguna", "?cols=titulo", 1280, []],
    ["en «Todas», la que ordena quita sitio al estado", "?plazo=todas", 1280, ["Importe", "Publicación", "Cierre"]],
    ["y si es una de las tres, están las tres", "?plazo=todas&orden=importe", 1280, ["Importe", "Cierre", "Estado"]],
    [
      "de las de «Marcos y SDA», la cifra que ordena y el cierre",
      "?orden=basados.desc,basados_organo.desc&cols=sistema,basados,basados_organo,cierre,score",
      1280,
      ["Contratos basados", "Cierre"],
    ],
  ])("con la ficha al lado, %s", async (_caso, url, ancho, nombres) => {
    conPantalla(ancho);
    pintar(url);
    await titular(/^\d /);
    fireEvent.click(filaDe("Redes"));
    await screen.findByRole("complementary", { name: "Inspector" });
    const cabeceras = screen.getAllByRole("columnheader").slice(2);
    expect(cabeceras.map((cabecera) => cabecera.textContent)).toEqual(
      nombres.map((nombre) => expect.stringContaining(nombre)),
    );
  });

  it("con la ficha al lado también se quitan y se ponen columnas", async () => {
    const enUrl = pintar();
    await titular(/^3 /);
    fireEvent.click(filaDe("Redes"));
    await screen.findByRole("complementary", { name: "Inspector" });
    await pulsar("Menú de Importe");
    await pulsar("Ocultar la columna");
    await enUrl("lic=b&cols=tecnologia,ccaa,cierre,score");
    expect(screen.queryByRole("columnheader", { name: /Importe/ })).not.toBeInTheDocument();
    await pulsar("Columnas");
    fireEvent.click(await screen.findByRole("checkbox", { name: "Lotes" }));
    expect(await screen.findByRole("columnheader", { name: /Lotes/ })).toBeInTheDocument();
  });

  it("volver de la ficha completa deja la tabla a la altura en que estaba", async () => {
    pintar();
    await titular(/^3 /);
    const caja = () => screen.getByRole("table").closest('[class*="overflow-auto"]')!;
    fireEvent.click(screen.getByRole("row", { name: /Redes del campus/ }));
    fireEvent.scroll(caja(), { target: { scrollTop: 640 } });
    await pulsar("expandir");
    await pulsar("volver");
    await titular(/^3 /);
    expect(caja().scrollTop).toBe(640);
    // El botón que tenía el foco ya no está: a la fila de la que se salió, y otra vez al cerrarla.
    expect(filaDe("Redes")).toHaveFocus();
    (await boton("cerrar inspector")).focus();
    await pulsar("cerrar inspector");
    await waitFor(() => expect(screen.queryByRole("complementary", { name: "Inspector" })).not.toBeInTheDocument());
    expect(filaDe("Redes")).toHaveFocus();
  });

  it("el título es un enlace a su ficha: con Ctrl o el botón central, el navegador la abre aparte", async () => {
    const abrirAparte = vi.spyOn(window, "open").mockReturnValue(null);
    pintar();
    await titular(/^3 /);
    const enlace = screen.getByRole("link", { name: REDES });
    expect(enlace).toHaveAttribute("href", "/detalle?lic=b");
    // jsdom no navega: lo que se mira es si la pantalla se lo ha quedado.
    const delNavegador = vi.fn((event: Event) => event.preventDefault());
    enlace.closest("tr")!.parentElement!.addEventListener("click", delNavegador);
    fireEvent.click(enlace, { ctrlKey: true });
    expect(delNavegador.mock.results).toHaveLength(1);
    expect(screen.queryByRole("complementary", { name: "Inspector" })).not.toBeInTheDocument();
    expect(abrirAparte).not.toHaveBeenCalled();

    // En el resto de la fila no hay enlace que abrir: se hace lo mismo.
    fireEvent.click(filaDe("Redes"), { metaKey: true });
    fireEvent.keyDown(filaDe("Redes"), { key: "Enter", ctrlKey: true });
    expect(abrirAparte.mock.calls).toEqual(Array(2).fill(["/detalle?lic=b", "_blank", "noopener"]));
    expect(screen.queryByRole("complementary", { name: "Inspector" })).not.toBeInTheDocument();

    fireEvent.click(enlace);
    expect(await screen.findByRole("complementary", { name: "Inspector" })).toHaveTextContent(REDES);
    // Pulsarlo le da el foco, y las teclas son de la fila. Su pista no se queda abierta: el primer Esc sería para ella.
    fireEvent.pointerDown(enlace);
    act(() => enlace.focus());
    expect(filaDe("Redes")).toHaveFocus();
    expect(screen.queryByRole("tooltip")).not.toBeInTheDocument();
  });

  it("al pasar a las cerradas se anuncia cuántas hay, y no que lo marcado ya no está", async () => {
    render(<LiveRegion />);
    pintar();
    await titular(/^3 /);
    fireEvent.click(screen.getByRole("checkbox", { name: `Seleccionar ${REDES}` }));
    const anuncio = document.querySelector("[aria-live]")!;
    await waitFor(() => expect(anuncio).toHaveTextContent("1 seleccionada"));
    await pulsar("Cerradas", screen.getAllByRole("group", { name: "Qué licitaciones se ven" })[0]);
    await titular(/^2 licitaciones cerradas/);
    await waitFor(() => expect(anuncio).toHaveTextContent(/^2 licitaciones$/));
    await pulsar("Abiertas", screen.getAllByRole("group", { name: "Qué licitaciones se ven" })[0]);
    await titular(/^3 /);
    expect(anuncio).toHaveTextContent(/^3 licitaciones$/);
  });

  it("marcar se anuncia, y desde la fila marcada se salta a la barra con lo que se puede hacer", async () => {
    render(<LiveRegion />);
    pintar();
    await titular(/^3 /);
    const casilla = screen.getByRole("checkbox", { name: `Seleccionar ${REDES}` });
    casilla.focus();
    fireEvent.click(casilla);
    expect(await screen.findAllByText("1 seleccionada")).toHaveLength(2);
    fireEvent.click(within(filaDe("Redes")).getByRole("button", { name: "Ir a la selección" }));
    const barra = screen.getByRole("group", { name: "Selección" });
    expect(barra).toHaveFocus();
    expect(screen.queryByRole("complementary", { name: "Inspector" })).not.toBeInTheDocument();
    fireEvent.click(within(barra).getByRole("button", { name: "Limpiar selección" }));
    expect(filaDe("Redes")).toHaveFocus();
  });

  it("lo marcado se conserva al filtrar, y se sigue en bloque", async () => {
    pintar();
    await titular(/^3 /);
    fireEvent.click(screen.getByRole("checkbox", { name: `Seleccionar ${SAP}` }));
    await pulsar("Madrid, 2 licitaciones", screen.getAllByRole("rowgroup")[0]);
    await titular(/^2 /);
    fireEvent.click(screen.getByRole("checkbox", { name: `Seleccionar ${REDES}` }));
    expect(await screen.findByText("2 seleccionadas")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Seguir" }));
    expect(h.seguir.mock.calls).toEqual([["a"], ["b"]]);
  });

  it("al seguir en bloque lo dice, y deshacer no suelta las que ya se seguían", async () => {
    const avisar = vi.spyOn(toast, "success").mockImplementation(() => undefined);
    h.seguidas = new Set(["a"]);
    pintar();
    await titular(/^3 /);
    fireEvent.click(screen.getByRole("checkbox", { name: "Seleccionar todas las que se ven" }));
    fireEvent.click(screen.getByRole("button", { name: "Seguir" }));
    expect(h.seguir.mock.calls).toEqual([["b"], ["c"]]);
    await waitFor(() => expect(avisar).toHaveBeenCalled());
    const [mensaje, opciones] = avisar.mock.calls[0];
    expect(mensaje).toBe("Sigues 2 licitaciones más");
    (opciones!.action as unknown as { onClick: () => void }).onClick();
    expect(h.dejar.mock.calls).toEqual([["b"], ["c"]]);
  });

  it("sin la lista de favoritos no se sabe cuáles ya se seguían: no ofrece deshacer", async () => {
    const avisar = vi.spyOn(toast, "success").mockImplementation(() => undefined);
    h.conFavoritos = false;
    h.seguir.mockResolvedValue(true);
    pintar();
    await titular(/^3 /);
    fireEvent.click(screen.getByRole("checkbox", { name: "Seleccionar todas las que se ven" }));
    fireEvent.click(screen.getByRole("button", { name: "Seguir" }));
    await waitFor(() => expect(avisar).toHaveBeenCalledExactlyOnceWith("Sigues 3 licitaciones más", {}));
  });

  it("si alguna no se guarda no dice que la sigues, ni la suelta al deshacer, y la deja marcada", async () => {
    const avisar = vi.spyOn(toast, "success").mockImplementation(() => undefined);
    h.seguir.mockImplementation(async (id) => id !== "b");
    pintar();
    await titular(/^3 /);
    fireEvent.click(screen.getByRole("checkbox", { name: "Seleccionar todas las que se ven" }));
    fireEvent.click(screen.getByRole("button", { name: "Seguir" }));
    await waitFor(() => expect(avisar).toHaveBeenCalled());
    const [mensaje, opciones] = avisar.mock.calls[0];
    expect(mensaje).toBe("Sigues 2 de 3 licitaciones más");
    (opciones!.action as unknown as { onClick: () => void }).onClick();
    expect(h.dejar.mock.calls).toEqual([["a"], ["c"]]);
    expect(await screen.findByText("1 seleccionada")).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: `Seleccionar ${REDES}` })).toBeChecked();
  });

  it("exporta lo que se ve, con todos sus filtros, en su orden y con sus columnas", async () => {
    const descargar = vi.spyOn(seleccion, "descargarCsv").mockImplementation(() => undefined);
    pintar("?ccaa=Madrid&orden=importe.desc&cols=importe");
    await titular(/^2 /);
    fireEvent.click(screen.getAllByRole("button", { name: "Exportar la lista" })[0]);
    await waitFor(() => expect(descargar).toHaveBeenCalled());
    const [csv, nombre] = descargar.mock.calls[0];
    expect(csv.split("\n")).toEqual([
      "Expediente;Título;Órgano;Tipo de contrato;Importe (€);Identificador",
      `b;${REDES};;;250000;b`,
      `c;${OFIMATICA};;;;c`,
    ]);
    expect(nombre).toBe("licitaciones_abiertas");
  });

  it("compara las marcadas, y limpiar cierra también el comparador", async () => {
    pintar();
    await titular(/^3 /);
    for (const titulo of [SAP, REDES]) fireEvent.click(screen.getByRole("checkbox", { name: `Seleccionar ${titulo}` }));
    await pulsar("Comparar (2)");
    expect(await screen.findByRole("region", { name: "Comparador" })).toHaveTextContent("a,b");
    fireEvent.click(screen.getAllByRole("button", { name: "Limpiar selección" })[0]);
    await waitFor(() => expect(screen.queryByRole("region", { name: "Comparador" })).not.toBeInTheDocument());
    expect(screen.getByRole("checkbox", { name: `Seleccionar ${SAP}` })).not.toBeChecked();
  });

  it("la ficha va en la URL y en la pestaña del navegador, y cerrarla devuelve las dos", async () => {
    document.title = "Licitaciones | Outvey";
    const enUrl = pintar("?ccaa=Madrid");
    await titular(/^2 /);
    fireEvent.click(filaDe("Redes"));
    await enUrl("ccaa=Madrid&lic=b");
    await waitFor(() => expect(document.title).toBe(`${REDES} · b | Outvey`));
    await pulsar("cerrar inspector");
    await enUrl("ccaa=Madrid");
    await waitFor(() => expect(document.title).toBe("Licitaciones | Outvey"));
  });

  it("si falla el refresco con la ficha al lado, la tabla no recupera las columnas que no caben", async () => {
    const qc = crearQueryClientDePrueba();
    pintar("?lic=a", qc);
    await titular(/^3 /);
    expect(await screen.findByRole("complementary", { name: "Inspector" })).toBeInTheDocument();
    const columnas = screen.getAllByRole("columnheader").length;
    api.mockImplementation(async () => respuesta(500, {}));
    const queryKey = licitacionKeys.detail("a");
    await qc.invalidateQueries({ queryKey });
    await waitFor(() => expect(qc.getQueryState(queryKey)?.status).toBe("error"));
    expect(screen.getByRole("complementary", { name: "Inspector" })).toBeInTheDocument();
    expect(screen.getAllByRole("columnheader")).toHaveLength(columnas);
  });

  it("abierta desde el Radar, volver y Esc llevan al Radar con ella", async () => {
    pintar("?lic=a&ficha=completa&origen=%2Fradar");
    await pulsar("Volver al Radar");
    expect(router.push).toHaveBeenLastCalledWith("/radar?ver=a");
    router.push.mockClear();
    fireEvent.keyDown(window, { key: "Escape" });
    expect(router.push).toHaveBeenLastCalledWith("/radar?ver=a");
  });

  it("solo son nuevas las publicadas desde la última visita; en la primera, ninguna", async () => {
    localStorage.setItem("lsap:v1:detalle_last_viewed", JSON.stringify(Date.parse("2026-12-15")));
    pintar();
    await titular(/^3 /);
    expect(screen.getAllByText("Publicada desde tu última visita")).toHaveLength(1);
    expect(within(screen.getByRole("row", { name: /Soporte SAP/ })).getByText(/última visita/)).toBeInTheDocument();
  });

  it("sin visita anterior no marca ninguna", async () => {
    pintar();
    await titular(/^3 /);
    expect(screen.queryByText("Publicada desde tu última visita")).not.toBeInTheDocument();
  });
});

describe("EnPlazoView: abiertas, cerradas o todas", () => {
  const selector = () => screen.getAllByRole("group", { name: "Qué licitaciones se ven" })[0];
  const elegir = (plazo: string) => pulsar(plazo, selector());
  const columnas = () => screen.getAllByRole("columnheader").map((cabecera) => cabecera.textContent!);

  it("de entrada, las abiertas: las cerradas no se piden hasta que se eligen", async () => {
    const enUrl = pintar("?ccaa=Madrid");
    await titular(/^2 licitaciones abiertas en Madrid$/);
    expect(await boton("Abiertas", selector())).toHaveAttribute("aria-pressed", "true");
    expect(pedidas(api, "fuera-de-plazo")).toEqual([]);

    await elegir("Cerradas");
    await titular(/^1 licitación cerrada en Madrid$/);
    expect(titulos()).toEqual([ORACLE]);
    await enUrl("ccaa=Madrid&plazo=cerradas");
    expect(screen.getByText("Sin las publicaciones agregadas de Cataluña")).toBeInTheDocument();

    await elegir("Todas");
    await titular(/^3 licitaciones en Madrid$/);
    await enUrl("ccaa=Madrid&plazo=todas");
    expect(pedidas(api, "fuera-de-plazo")).toHaveLength(1);
    // Por eso son más que las abiertas y las cerradas juntas.
    expect(screen.getByText("Con anuncios previos y las sin plazo")).toBeInTheDocument();

    // «Atrás» y «Deshacer» vuelven al plazo de antes, como a cualquier filtro.
    expect(enUrl.pasos()[0]).toBe("push");
    await pulsar("Deshacer");
    await titular(/^1 licitación cerrada en Madrid$/);
  });

  it("CU-36 — en un marco cerrado los basados no se cuentan, y no dice «Sin dato»", async () => {
    const marco = (id_externo: string, titulo: string, mas: object) =>
      licitacion({ id_externo, titulo, sistema_contratacion: "marco", ...mas });
    items = [marco("a", "Marco abierto", { negocio_enlazado: null, negocio_del_organo: null })];
    fuera = () => fueraDePlazo([marco("c", "Marco cerrado", { estado: "RES", fecha_limite: "2026-11-10" })]);
    pintar("?plazo=todas&cols=basados,basados_organo");
    await titular(/^2 licitaciones$/);
    const celdas = (titulo: string) =>
      within(filaDe(titulo))
        .getAllByRole("cell")
        .slice(2)
        .map((celda) => celda.textContent);
    expect(celdas("Marco cerrado")).toEqual(["—", "—"]);
    // La fuente no da los del abierto.
    expect(celdas("Marco abierto")).toEqual(["Sin dato", "Sin dato"]);
  });

  it("las cerradas enseñan cómo acabaron, y se filtran por ello", async () => {
    const enUrl = pintar("?plazo=cerradas");
    await titular(/^2 licitaciones cerradas$/);
    // La que ha cerrado hace menos, primero.
    expect(titulos()).toEqual([ORACLE, NOMINAS]);
    expect(columnas().join()).toMatch(/Adjudicatario.*Adjudicado/);
    expect(columnas().join()).not.toMatch(/Score/);
    const porCierre = () => within(screen.getByRole("columnheader", { name: /^Cierre/ })).getByText("Cierre");
    fireEvent.click(porCierre());
    expect(titulos()).toEqual([NOMINAS, ORACLE]);
    fireEvent.click(porCierre());
    expect(titulos()).toEqual([ORACLE, NOMINAS]);
    await pulsar(/^Con una sola oferta\W+1$/);
    await titular(/^1 licitación cerrada con 1 oferta$/);
    await enUrl("plazo=cerradas&ofertas_min=1&ofertas_max=1");
    await pulsar("Quitar todos");
    await pulsar("Uno, S.L.", filaDe(ORACLE));
    await pulsar("Ver solo Uno, S.L.");
    await titular(/^1 licitación cerrada adjudicada a Uno, S\.L\.$/);
  });

  it("lo que no traen las cerradas no se ofrece, y su filtro se avisa sin aplicarlo ni perderlo", async () => {
    const enUrl = pintar("?score_min=75");
    await titular(/^1 licitación abierta con Score/);
    await elegir("Cerradas");
    await titular(/^2 licitaciones cerradas$/);
    expect(screen.getByText("Las cerradas no traen Score.")).toBeInTheDocument();
    await enUrl("score_min=75&plazo=cerradas");

    await pulsar("Añadir filtro");
    const menu = await screen.findByRole("dialog", { name: "Añadir filtro" });
    expect(within(menu).queryByRole("button", { name: "Score" })).not.toBeInTheDocument();
    expect(within(menu).getByRole("button", { name: "Ofertas" })).toBeInTheDocument();
    fireEvent.keyDown(menu, { key: "Escape" });

    await elegir("Abiertas");
    await titular(/^1 licitación abierta con Score/);
    await elegir("Cerradas");
    await pulsar("Quitarlo");
    await enUrl("plazo=cerradas");
  });

  it("todas las columnas de las cerradas se pueden enseñar", async () => {
    fuera = () => fueraDePlazo([{ ...COMPLETA, estado: "RES" }, CERRADAS[1]]);
    const suyas = COLUMNAS.filter((columna) => aplica(columna, "cerradas"));
    pintar(`?plazo=cerradas&cols=${suyas.join()}`);
    await titular(/^2 /);
    const celdas = (titulo: string) => {
      const textos = within(filaDe(titulo))
        .getAllByRole("cell")
        .slice(2)
        .map((celda) => celda.textContent!.replace(/\s/g, " "));
      return Object.fromEntries(suyas.map((columna, i) => [columna, textos[i]]));
    };
    expect(celdas(COMPLETA.titulo)).toMatchObject({
      adjudicatario: "Uno, S.L.yDos, S.A.",
      adjudicado: "80.000 €",
      baja_real: "20%",
      ofertas: "4 ofertas",
      pyme: "Pyme",
    });
    expect(celdas(NOMINAS)).toMatchObject({ baja_real: "Sin dato", pyme: "Sin dato del tamaño" });
  });

  it("escrito, «cerradas» cambia lo que se ve además de filtrar", async () => {
    const enUrl = pintar();
    await titular(/^3 /);
    fireEvent.change(campoDeFiltro(), { target: { value: "SAP cerradas en 2025" } });
    fireEvent.submit(campoDeFiltro());
    await titular(/^1 licitación cerrada de SAP con cierre del 1 ene 2025 al 31 dic 2025$/);
    await enUrl("tecnologia=SAP&cierre_desde=2025-01-01&cierre_hasta=2025-12-31&plazo=cerradas");
  });

  it("escrito entre las abiertas, el nombre de quien ganó se reconoce al llegar las cerradas", async () => {
    const enUrl = pintar("?q=erp");
    await titular(/que hablan de «erp»$/);
    const escribir = (frase: string) => fireEvent.change(campoDeFiltro(), { target: { value: frase } });
    escribir("adjudicadas a Uno");
    expect(screen.getByText(/^Busco entre las cerradas/).parentElement).toHaveTextContent("«Uno»");
    fireEvent.submit(campoDeFiltro());
    await enUrl("q=erp&plazo=cerradas&adjudicatario=Uno,+S.L.");

    // El que no es de ninguna se queda como texto.
    await elegir("Abiertas");
    escribir("adjudicadas a Nadie");
    fireEvent.submit(campoDeFiltro());
    await enUrl("q=Nadie&plazo=cerradas&adjudicatario=Uno,+S.L.");
  });

  it("lo que no se entiende al llegar las cerradas vuelve al campo, y lo dice", async () => {
    const enUrl = pintar();
    await titular(/^3 /);
    campoDeFiltro().focus();
    fireEvent.change(campoDeFiltro(), { target: { value: "SAP cerradas sin mantenimiento" } });
    fireEvent.submit(campoDeFiltro());
    await enUrl("tecnologia=SAP&plazo=cerradas");
    await waitFor(() => expect(campoDeFiltro()).toHaveValue("sin mantenimiento"));
    expect(screen.getByText("No entiendo:", { exact: false })).toBeInTheDocument();
    expect(campoDeFiltro()).toHaveFocus();
  });

  it("lo que no se entiende al llegar las cerradas vuelve al campo, y lo dice", async () => {
    const enUrl = pintar();
    await titular(/^3 /);
    campoDeFiltro().focus();
    fireEvent.change(campoDeFiltro(), { target: { value: "SAP cerradas sin mantenimiento" } });
    fireEvent.submit(campoDeFiltro());
    await enUrl("tecnologia=SAP&plazo=cerradas");
    await waitFor(() => expect(campoDeFiltro()).toHaveValue("sin mantenimiento"));
    expect(screen.getByText("No entiendo:", { exact: false })).toBeInTheDocument();
    expect(campoDeFiltro()).toHaveFocus();
  });

  it("un órgano que solo tiene abiertas sigue siendo ese órgano al llegar las cerradas", async () => {
    enPlazo = () => ({ items: [{ ...ITEMS[0], organo_contratacion: "Ayuntamiento de Madrid" }], total: 1 });
    fuera = () => fueraDePlazo(CERRADAS.map((item) => ({ ...item, organo_contratacion: "Otro" })));
    const enUrl = pintar();
    await titular(/^1 /);
    fireEvent.change(campoDeFiltro(), { target: { value: "del Ayuntamiento de Madrid adjudicadas a Uno" } });
    fireEvent.submit(campoDeFiltro());
    // La empresa solo se reconoce cuando ya han llegado.
    await enUrl("organo=Ayuntamiento+de+Madrid&plazo=cerradas&adjudicatario=Uno,+S.L.");
  });

  it("si se pide otra cosa antes de que lleguen, manda lo último", async () => {
    let llegan = () => {};
    fuera = () => new Promise((resolve) => (llegan = () => resolve(fueraDePlazo(CERRADAS))));
    const enUrl = pintar();
    await titular(/^3 /);
    fireEvent.change(campoDeFiltro(), { target: { value: "adjudicadas a Uno" } });
    fireEvent.submit(campoDeFiltro());
    await enUrl("q=Uno&sin_adjudicatario=-&plazo=cerradas");
    await pulsar("Quitar todos");
    llegan();
    await titular(/^2 licitaciones cerradas$/);
    await enUrl("plazo=cerradas");
  });

  it("si se quita un filtro antes de que lleguen, no vuelve", async () => {
    let llegan = () => {};
    fuera = () => new Promise((resolve) => (llegan = () => resolve(fueraDePlazo(CERRADAS))));
    const enUrl = pintar("?ccaa=Madrid");
    await titular(/en Madrid$/);
    fireEvent.change(campoDeFiltro(), { target: { value: "adjudicadas a Uno" } });
    fireEvent.submit(campoDeFiltro());
    await enUrl("ccaa=Madrid&q=Uno&sin_adjudicatario=-&plazo=cerradas");
    await pulsar(/^Quitar .*Madrid/, screen.getByRole("heading", { level: 1 }));
    llegan();
    await waitFor(() => expect(titulos()).toEqual([NOMINAS]));
    await enUrl("q=Uno&sin_adjudicatario=-&plazo=cerradas");
  });

  it("con las cerradas ya cargadas, la frase se lee igual, y deshacerla es un solo paso", async () => {
    const enUrl = pintar("?ccaa=Madrid");
    await titular(/en Madrid$/);
    await elegir("Cerradas");
    await titular(/^1 licitación cerrada en Madrid$/);
    await elegir("Abiertas");
    await enUrl("ccaa=Madrid");
    const antes = enUrl.pasos().length;
    fireEvent.change(campoDeFiltro(), { target: { value: "adjudicadas a Uno" } });
    fireEvent.submit(campoDeFiltro());
    await enUrl("ccaa=Madrid&adjudicatario=Uno,+S.L.&plazo=cerradas");
    await titular(/^1 licitación cerrada /);
    expect(titulos()).toEqual([ORACLE]);
    expect(
      enUrl
        .pasos()
        .slice(antes)
        .filter((paso) => paso === "push").length,
    ).toBeLessThanOrEqual(1);
    fireEvent.keyDown(document.body, { key: "z", ctrlKey: true });
    await enUrl("ccaa=Madrid");
  });

  it("del Resumen se llega «desde hoy», que a las cerradas no se lleva", async () => {
    const enUrl = pintar("?solo_abiertas=true&cierre_desde=2026-12-31");
    await titular(/^3 licitaciones abiertas/);
    await elegir("Cerradas");
    await titular(/^2 licitaciones cerradas$/);
    await enUrl("solo_abiertas=true&plazo=cerradas");
  });

  it("si fallan las abiertas, avisa de que pueden faltar las que han cerrado hoy", async () => {
    enPlazo = () => respuesta(503, { detail: "Base de datos ocupada" });
    pintar("?plazo=cerradas");
    await titular(/^2 licitaciones cerradas$/);
    const aviso = await screen.findByText("Pueden faltar las que han cerrado hoy.");
    enPlazo = () => ({ items, total: items.length });
    await pulsar("Reintentar");
    await waitFor(() => expect(aviso).not.toBeInTheDocument());
    expect(screen.getByRole("heading", { level: 1 })).toHaveFocus();
    expect(titulos()).toHaveLength(2);
  });

  it("el texto se busca entre las que se enseñan", async () => {
    pintar("?q=campus&plazo=cerradas");
    await titular(/^1 licitación cerrada que habla de «campus»$/);
    expect(titulos()).toEqual([NOMINAS]);
    expect(pedidas(api, "/licitaciones/ids")).toEqual(["GET /api/v1/licitaciones/ids?q=campus&organization_id=3"]);
  });

  it("los enlaces de antes al histórico enseñan todas", async () => {
    pintar("?historico=1&ccaa=Madrid");
    await titular(/^3 licitaciones en Madrid$/);
  });

  it("sin ninguna entre las abiertas, lleva a todas con los mismos filtros", async () => {
    const enUrl = pintar("?ccaa=Aragón");
    expect(await screen.findByText("Ninguna licitación abierta cumple todo eso")).toBeInTheDocument();
    await pulsar("Buscar en todas");
    await titular(/^1 licitación en Aragón$/);
    await enUrl("ccaa=Aragón&plazo=todas");
    // El botón se va: el foco no puede quedarse en ninguna parte.
    expect(screen.getByRole("heading", { level: 1 })).toHaveFocus();
  });

  // Entre las abiertas y las cerradas no están todas: se va a las mismas desde las dos.
  it("sin ninguna entre las cerradas, también lleva a todas", async () => {
    pintar("?ccaa=Cataluña&plazo=cerradas");
    await pulsar("Buscar en todas");
    await titular(/^1 licitación en Cataluña$/);
  });

  it("sin ninguna abierta y sin filtros, también", async () => {
    items = [];
    const enUrl = pintar();
    expect(await screen.findByText("Hoy no hay ninguna licitación abierta")).toBeInTheDocument();
    await pulsar("Ver todas");
    await titular(/^2 licitaciones$/);
    await enUrl("plazo=todas");
  });

  it("agrupadas por empresa, los grupos también van de cincuenta en cincuenta", async () => {
    fuera = () =>
      fueraDePlazo(
        Array.from({ length: 70 }, (_, i) =>
          licitacion({ id_externo: `g${i}`, estado: "RES", adjudicatarios: [`Empresa ${i}`] }),
        ),
      );
    pintar("?plazo=cerradas&grupo=adjudicatario");
    await titular(/^70 /);
    const grupos = () => screen.getAllByRole("checkbox", { name: /^Seleccionar el grupo/ });
    expect(grupos()).toHaveLength(50);
    await pulsar("Ver 20 grupos más");
    expect(grupos()).toHaveLength(70);
  });

  it("la exportada lleva el nombre de lo que se ve y sus columnas", async () => {
    const descargar = vi.spyOn(seleccion, "descargarCsv").mockImplementation(() => undefined);
    pintar("?plazo=cerradas&cols=adjudicatario,adjudicado");
    await titular(/^2 /);
    fireEvent.click(screen.getAllByRole("button", { name: "Exportar la lista" })[0]);
    await waitFor(() => expect(descargar).toHaveBeenCalled());
    const [csv, nombre] = descargar.mock.calls[0];
    expect(csv.split("\n")[1]).toBe(`r;${ORACLE};;;Uno, S.L.;40000;r`);
    expect(nombre).toBe("licitaciones_cerradas");
  });

  it("mientras llegan dice que tardan, y si fallan, qué ha fallado", async () => {
    let falla = () => {};
    fuera = () =>
      new Promise((resolve) => (falla = () => resolve(respuesta(503, { detail: "Base de datos ocupada" }))));
    pintar("?plazo=cerradas");
    expect(await screen.findByRole("status", { name: "Cargando las licitaciones cerradas" })).toBeInTheDocument();
    expect(screen.getByText(/^Las cerradas son decenas de miles/)).toBeInTheDocument();
    falla();
    expect(await screen.findByText("No hemos podido cargar las licitaciones cerradas")).toBeInTheDocument();
    // Las abiertas siguen ahí, y volver a las cerradas las pide otra vez.
    await elegir("Abiertas");
    await titular(/^3 licitaciones abiertas$/);
    fuera = () => fueraDePlazo(CERRADAS);
    await elegir("Cerradas");
    await titular(/^2 licitaciones cerradas$/);
  });

  it("en el móvil, con sus órdenes", async () => {
    h.modo = "tarjeta";
    const enUrl = pintar("?plazo=cerradas");
    await titular(/^2 /);
    const orden = screen.getByRole("combobox", { name: "Ordenar por" });
    expect(orden).toHaveDisplayValue("Últimas en cerrar");
    fireEvent.change(orden, { target: { value: "adjudicado.desc" } });
    expect(titulos()).toEqual([NOMINAS, ORACLE]);
    await enUrl("plazo=cerradas&orden=adjudicado.desc");
  });
});

describe("EnPlazoView: cuando no hay lista", () => {
  it("vacía, ofrece quitar justo el filtro que la vacía y dice cuántas saldrían", async () => {
    const enUrl = pintar("?ccaa=Cataluña&tecnologia=MICROSOFT");
    expect(await screen.findByText("Ninguna licitación abierta cumple todo eso")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Avísame cuando salga una" })).toHaveAttribute(
      "href",
      `/mi-watchlist?prefill=${encodeURIComponent(JSON.stringify({ tecnologia: "MICROSOFT", ccaa: "Cataluña" }))}`,
    );
    await pulsar(/^Quitar «en Cataluña»\s*1 licitación$/);
    await titular(/^1 licitación abierta de Microsoft/);
    await enUrl("tecnologia=MICROSOFT");
    // El botón pulsado ya no está: el foco no puede quedarse en ninguna parte.
    expect(screen.getByRole("heading", { level: 1 })).toHaveFocus();
  });

  it("con texto y etiqueta a la vez ofrece quitar cada uno, sin una cifra que no se sabe", async () => {
    items = [ITEMS[0]];
    pintar("?q=campus&etiqueta=7");
    const vacio = (await screen.findByText("Ninguna licitación abierta cumple todo eso")).parentElement!;
    expect(await boton("Quitar «con tu etiqueta Urgente»", vacio)).toBeInTheDocument();
    expect(await boton("Quitar el texto «campus»", vacio)).toBeInTheDocument();
    expect(screen.queryByText("Quitando uno de los filtros sí hay.")).not.toBeInTheDocument();
  });

  it("de una provincia, el aviso solo si es de las que se pueden vigilar", async () => {
    pintar("?provincia=Huelva");
    expect(await screen.findByRole("link", { name: "Avísame cuando salga una" })).toBeInTheDocument();
    cleanup();
    pintar("?provincia=Murcia");
    expect(await screen.findByText("Ninguna licitación abierta cumple todo eso")).toBeInTheDocument();
    await waitFor(() => expect(pedidas(api, "/meta/filters")).toHaveLength(2));
    expect(screen.queryByRole("link", { name: "Avísame cuando salga una" })).not.toBeInTheDocument();
  });

  it("el aviso se lleva la poca competencia", async () => {
    pintar("?tecnologia=ORACLE&esperadas_max=1");
    expect(await screen.findByRole("link", { name: "Avísame cuando salga una" })).toHaveAttribute(
      "href",
      `/mi-watchlist?prefill=${encodeURIComponent(JSON.stringify({ tecnologia: "ORACLE", ofertas_max: "1" }))}`,
    );
  });

  it.each(["sin_tecnologia=SAP", "fecha_desde=2026-12-31&tecnologia=ORACLE", "procedimiento=3&esperadas_max=1"])(
    "no ofrece un aviso que no sabría guardar «%s»",
    async (filtro) => {
      pintar(`?ccaa=Cataluña&${filtro}`);
      expect(await screen.findByText("Ninguna licitación abierta cumple todo eso")).toBeInTheDocument();
      expect(screen.queryByRole("link", { name: "Avísame cuando salga una" })).not.toBeInTheDocument();
    },
  );

  it("si falla la búsqueda deja la lista, dice que está sin ella y no cuenta ni exporta como si casaran", async () => {
    const queCasan = buscar;
    buscar = () => respuesta(503, { detail: "Base de datos ocupada" });
    pintar("?q=campus&ccaa=Madrid");
    const aviso = await screen.findByText("No hemos podido buscar «campus».");
    // El otro filtro sigue puesto.
    expect(titulos()).toEqual([REDES, OFIMATICA]);
    await titular(/^Licitaciones abiertas/);
    for (const exportar of screen.getAllByRole("button", { name: "Exportar la lista" }))
      expect(exportar).toBeDisabled();

    buscar = queCasan;
    await pulsar("Reintentar");
    // El botón se va con el aviso: el foco no puede quedarse en ninguna parte.
    expect(screen.getByRole("heading", { level: 1 })).toHaveFocus();
    await titular(/^2 licitaciones abiertas/);
    expect(aviso).not.toBeInTheDocument();
  });

  it("si falla la búsqueda y aun así no hay ninguna, no promete cuántas saldrían", async () => {
    buscar = () => respuesta(503, { detail: "Base de datos ocupada" });
    pintar("?q=campus&ccaa=Cataluña&tecnologia=ORACLE");
    const vacio = (await screen.findByText("Ninguna licitación abierta cumple todo eso")).parentElement!;
    expect(await boton("Quitar «en Cataluña»", vacio)).toBeInTheDocument();
    expect(screen.queryByText("Quitando uno de los filtros sí hay.")).not.toBeInTheDocument();
    // Sin la búsqueda tampoco hay: quitarla no arregla nada.
    expect(within(vacio).queryByRole("button", { name: /campus/ })).not.toBeInTheDocument();
  });

  it("sin Score, la lista está entera, lo dice y se vuelve a pedir", async () => {
    enPlazo = () => ({ items, total: items.length, sin_score: true });
    pintar();
    await titular(/^3 /);
    const aviso = screen.getByText("No hemos podido calcular el Score.");
    enPlazo = () => ({ items, total: items.length, sin_score: false });
    await pulsar("Reintentar");
    await waitFor(() => expect(aviso).not.toBeInTheDocument());
    expect(titulos()).toHaveLength(3);
    // El aviso se va con su botón: el foco, al titular.
    expect(screen.getByRole("heading", { level: 1 })).toHaveFocus();
  });

  it("sin Score, su filtro espera sin vaciar la lista, y vuelve con él", async () => {
    enPlazo = () => ({
      items: items.map((item) => ({ ...item, score: null })),
      total: items.length,
      sin_score: true,
    });
    const enUrl = pintar("?score_min=75&ccaa=Madrid");
    await titular(/^2 licitaciones abiertas en Madrid$/);
    expect(screen.getByText(/La lista está sin ese filtro\./)).toBeInTheDocument();
    await pulsar("Madrid, 2 licitaciones", screen.getAllByRole("rowgroup")[0]);
    await enUrl("score_min=75");

    enPlazo = () => ({ items, total: items.length });
    await pulsar("Reintentar");
    await titular(/^1 licitación abierta con Score de 75 o más/);
  });

  it("sin los pliegos, su filtro también espera", async () => {
    enPlazo = () => ({
      items: items.map((item) => ({ ...item, pliegos: null, certificaciones: null })),
      sin_score: true,
      sin_pliegos: true,
    });
    pintar("?certificaciones=ENS&ccaa=Madrid&cols=certificaciones");
    await titular(/^2 licitaciones abiertas en Madrid$/);
    expect(screen.getByText("No hemos podido calcular el Score ni leer los pliegos.")).toBeInTheDocument();
    expect(screen.getByText(/La lista está sin ese filtro\./)).toBeInTheDocument();
    // Ni la tabla ni su menú dicen que los pliegos no estén leídos: no se sabe.
    expect(screen.queryByText(/Sin pliego leído/)).not.toBeInTheDocument();
    expect(screen.getAllByRole("cell", { name: "Sin dato" })).toHaveLength(2);
    await pulsar("Menú de Certificaciones, con filtro");
    const menu = await screen.findByRole("dialog", { name: "Columna Certificaciones" });
    expect(within(menu).getByText(/No hemos podido cargar este dato\./)).toBeInTheDocument();
    expect(within(menu).queryByRole("checkbox")).not.toBeInTheDocument();

    enPlazo = () => ({ items: items.map((item) => ({ ...item, certificaciones: ["ENS"] })) });
    await pulsar("Reintentar", menu);
    await titular(/^2 licitaciones abiertas en Madrid que piden ENS$/);
  });

  it("CU-36 — sin contar los contratos basados lo dice, y su filtro espera", async () => {
    const sda = licitacion({ id_externo: "s1", titulo: "SDA de nube", sistema_contratacion: "sda" });
    enPlazo = () => ({ items: [sda], sin_negocio: true });
    pintar("?basados_organo_min=1000&cols=basados_organo");
    await titular(/^1 licitación abierta$/);
    expect(screen.getByText("No hemos podido contar los contratos basados.")).toBeInTheDocument();
    expect(screen.getByText(/La lista está sin ese filtro\./)).toBeInTheDocument();
    // «Sin dato» sería decir que la fuente no lo da.
    expect(screen.getByRole("cell", { name: "—" })).toBeInTheDocument();
    expect(screen.queryByRole("cell", { name: "Sin dato" })).not.toBeInTheDocument();

    enPlazo = () => ({ items: [{ ...sda, negocio_del_organo: { contratos: 2, importe: 511_400 } }] });
    await pulsar("Reintentar");
    await waitFor(() => expect(screen.getByRole("row", { name: /SDA de nube/ })).toHaveTextContent(/511\.400/));
    expect(screen.queryByText(/No hemos podido/)).not.toBeInTheDocument();
  });

  describe("con el reloj en la mano", () => {
    beforeEach(() => {
      vi.useFakeTimers({ toFake: ["Date", "setTimeout", "clearTimeout"], shouldAdvanceTime: true });
      vi.setSystemTime(new Date("2026-12-31T10:00:00+01:00"));
    });
    // jsdom lleva `requestAnimationFrame` con este reloj: con uno a medias, no volvería a correr en los tests de después.
    // Se desmonta antes de vaciarlo: quitar el elemento con el foco pide otro fotograma.
    afterEach(async () => {
      cleanup();
      await act(() => vi.runOnlyPendingTimersAsync());
    });

    it("si tarda en cargar, a los cinco segundos ofrece no esperar más", async () => {
      enPlazo = () => new Promise(() => {});
      pintar();
      expect(await screen.findByRole("status", { name: "Cargando las licitaciones abiertas" })).toBeInTheDocument();
      expect(screen.queryByText("La lista tarda más de lo normal.")).not.toBeInTheDocument();
      await act(() => vi.advanceTimersByTimeAsync(5000));
      expect(screen.getByText("La lista tarda más de lo normal.")).toBeInTheDocument();

      // Reintentar pide otra, aunque la primera siga en vuelo, y vuelve a dar su tiempo.
      await pulsar("Reintentar");
      await waitFor(() => expect(pedidas(api, "/licitaciones/en-plazo")).toHaveLength(2));
      expect(screen.queryByText("La lista tarda más de lo normal.")).not.toBeInTheDocument();
      expect(screen.getByRole("heading", { level: 1 })).toHaveFocus();
      await act(() => vi.advanceTimersByTimeAsync(5000));
      expect(screen.getByText("La lista tarda más de lo normal.")).toBeInTheDocument();
    });

    it("la que cierra a una hora deja la lista a esa hora", async () => {
      items = [ITEMS[0], licitacion({ id_externo: "h", fecha_limite: "2026-12-31T10:30:00+01:00" })];
      pintar();
      await titular(/^2 /);
      await act(() => vi.advanceTimersByTimeAsync(31 * 60_000));
      await titular(/^1 licitación abierta$/);
    });
  });

  it("si falla lo dice y se reintenta", async () => {
    enPlazo = () => respuesta(503, { detail: "Base de datos ocupada" });
    pintar();
    expect(await screen.findByText("No hemos podido cargar las licitaciones abiertas")).toBeInTheDocument();
    enPlazo = () => ({ items, total: items.length });
    await pulsar("Reintentar");
    await titular(/^3 /);
  });
});

describe("EnPlazoView: en el móvil", () => {
  beforeEach(() => {
    h.modo = "tarjeta";
  });

  it("son tarjetas, y ordenar y filtrar van en la barra de arriba", async () => {
    const enUrl = pintar();
    await titular(/^3 /);
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    fireEvent.change(screen.getByRole("combobox", { name: "Ordenar por" }), {
      target: { value: "importe.desc" },
    });
    expect(titulos()).toEqual([REDES, SAP, OFIMATICA]);

    await pulsar("Filtros");
    const hoja = await screen.findByRole("dialog");
    // Al plegarse la que estaba abierta, la que se abre no puede quedar fuera de la vista.
    const aLaVista = vi.spyOn(Element.prototype, "scrollIntoView");
    await pulsar("Comunidad", hoja);
    const seccion = (await boton("Comunidad", hoja)).closest("section");
    await waitFor(() => expect(aLaVista.mock.contexts).toContain(seccion));
    fireEvent.click(within(hoja).getByRole("checkbox", { name: "Madrid, 2 licitaciones" }));
    await pulsar("Ver 2 licitaciones", hoja);
    await enUrl("orden=importe.desc&ccaa=Madrid");
    expect(await boton("Filtros (1)")).toBeInTheDocument();
    expect(titulos()).toEqual([REDES, OFIMATICA]);
  });

  it("en la hoja, quitarlos todos se deshace en el mismo sitio", async () => {
    const enUrl = pintar("?ccaa=Madrid&score_max=90");
    await titular(/^1 /);
    const apuntar = vi.spyOn(window.history, "pushState");
    const filtros = await boton("Filtros (2)");
    // La hoja se descarga al abrirla: un segundo toque mientras llega no apunta otro paso.
    fireEvent.click(filtros);
    fireEvent.click(filtros);
    expect(apuntar).toHaveBeenCalledOnce();
    const hoja = await screen.findByRole("dialog");
    await pulsar("Quitar todos", hoja);
    await enUrl("");
    await pulsar("Deshacer", hoja);
    await enUrl("ccaa=Madrid&score_max=90");
  });

  it("los títulos son encabezados sin saltos: un nivel por debajo del titular, o del de su grupo", async () => {
    pintar();
    await titular(/^3 /);
    expect(screen.getAllByRole("heading", { level: 2 }).map((t) => t.textContent)).toEqual([SAP, REDES, OFIMATICA]);
    fireEvent.change(screen.getByRole("combobox", { name: "Agrupar por" }), {
      target: { value: "ccaa" },
    });
    expect(await screen.findByRole("heading", { level: 2, name: /^Madrid\s*2 licitaciones/ })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 3, name: REDES })).toBeInTheDocument();
  });

  it("volver de la ficha deja la lista donde estaba", async () => {
    pintar();
    await titular(/^3 /);
    const pantalla = () => screen.findByRole("region", { name: "Licitaciones abiertas" });
    const enlace = () => screen.findByRole("link", { name: REDES });
    fireEvent.scroll(await pantalla(), { target: { scrollTop: 900 } });
    (await enlace()).focus();
    fireEvent.click(await enlace());
    // Sin sitio para ponerla al lado, la ficha es la completa. El foco entra con ella y vuelve a su tarjeta.
    expect(await screen.findByRole("article", { name: "Ficha completa" })).toHaveTextContent("b");
    expect(screen.getByRole("article", { name: "Ficha completa" })).toHaveFocus();
    await pulsar("volver");
    expect((await pantalla()).scrollTop).toBe(900);
    expect(await enlace()).toHaveFocus();
  });

  it("pedir más lleva el foco a la primera tarjeta nueva", async () => {
    items = Array.from({ length: 60 }, (_, i) =>
      licitacion({ id_externo: `l${i}`, titulo: `Lote ${i}`, score: 99 - i }),
    );
    pintar();
    await titular(/^60 /);
    await pulsar("Ver 10 más");
    expect(screen.getByRole("link", { name: "Lote 50" })).toHaveFocus();
  });

  it("la tarjeta dice la comunidad además del órgano", async () => {
    pintar();
    await titular(/^3 /);
    const tarjeta = screen.getByRole("checkbox", { name: `Seleccionar ${SAP}` }).closest("li");
    expect(tarjeta).toHaveTextContent("Cataluña");
  });

  it("CU-36 — la tarjeta de un marco dice los contratos basados aunque no publiquen importe", async () => {
    const titulo = "SDA de nube";
    items = [
      licitacion({
        id_externo: "s1",
        titulo,
        negocio_enlazado: { contratos: 1, importe: null },
        negocio_del_organo: { contratos: 3, importe: 511_400 },
      }),
    ];
    pintar();
    await titular(/^1 /);
    const tarjeta = screen.getByRole("checkbox", { name: `Seleccionar ${titulo}` }).closest("li");
    expect(tarjeta).toHaveTextContent("Contratos basados en 12 meses: 1 contrato sin importe");
    expect(tarjeta).toHaveTextContent(/Basados del órgano en 12 meses: 511/);
  });

  it("si falla la búsqueda, la hoja de filtros tampoco dice cuántas hay", async () => {
    buscar = () => respuesta(503, { detail: "Base de datos ocupada" });
    pintar("?q=campus");
    await screen.findByText("No hemos podido buscar «campus».");
    await pulsar("Filtros (1)");
    expect(await boton("Ver licitaciones", await screen.findByRole("dialog"))).toBeInTheDocument();
  });

  it("las etiquetas del equipo también se eligen en la hoja de filtros", async () => {
    const enUrl = pintar();
    await titular(/^3 /);
    await pulsar("Filtros");
    const hoja = await screen.findByRole("dialog");
    await pulsar("Etiqueta", hoja);
    await pulsar("Urgente", hoja);
    await enUrl("etiqueta=7");
    expect(await boton(/^Etiqueta\s*Urgente$/, hoja)).toBeInTheDocument();
  });

  it("la hoja se abre con todo plegado y, lo primero, los filtros ya puestos", async () => {
    items = [...ITEMS, COMPLETA];
    pintar("?garantia=5");
    await titular(/^1 /);
    await pulsar("Filtros (1)");
    const hoja = await screen.findByRole("dialog");
    const secciones = within(hoja)
      .getAllByRole("button", { expanded: false })
      .map((seccion) => seccion.textContent);
    expect(secciones.slice(0, 2)).toEqual(["Garantía definitiva5%", "Tecnología"]);
    expect(within(hoja).queryAllByRole("button", { expanded: true })).toEqual([]);
  });

  it("en la hoja, la etiqueta puesta va delante y lo excluido no parece elegido", async () => {
    pintar("?etiqueta=7&sin_ccaa=Madrid");
    await titular(/fuera de Madrid con tu etiqueta Urgente$/);
    await pulsar("Filtros (2)");
    const hoja = await screen.findByRole("dialog");
    expect(await boton(/^Comunidad\s*fuera de Madrid$/, hoja)).toBeInTheDocument();
    expect(within(hoja).getAllByRole("button", { expanded: false })[0]).toHaveTextContent(/^Etiqueta/);
  });
});
