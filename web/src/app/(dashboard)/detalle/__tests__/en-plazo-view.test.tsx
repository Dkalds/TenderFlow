/**
 * CU-02 — Licitaciones en plazo: que los filtros, el orden, los grupos, la URL y la tabla se
 * muevan juntos. Todo va de verdad (los menús, la lectura de la frase, las consultas)
 * salvo la API y las piezas que ya prueba la ficha.
 */
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { withNuqsTestingAdapter } from "nuqs/adapters/testing";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { conProveedores } from "@/test/proveedores";
import { crearQueryClientDePrueba } from "@/test/query-client";
import { pedidas, respuesta, servir } from "@/test/respuesta-api";

const h = vi.hoisted(() => ({ modo: "anclado" as "anclado" | "tarjeta", seguir: vi.fn(), exportar: vi.fn() }));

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
  DetalleInspectorPanel: (props: { licitacion: { titulo: string } | null; onExpandir?: () => void }) =>
    props.licitacion && (
      <aside aria-label="Inspector">
        {props.licitacion.titulo}
        <button onClick={props.onExpandir}>expandir</button>
      </aside>
    ),
}));
vi.mock("../_components/detalle-ficha-completa", () => ({
  DetalleFichaCompleta: ({ onVolver }: { onVolver: () => void }) => <button onClick={onVolver}>volver</button>,
}));

import * as seleccion from "../_components/detalle-seleccion";
import { EnPlazoView } from "../_components/en-plazo-view";
import { licitacion } from "../_lib/en-plazo/__tests__/fixtures";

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

let items = ITEMS;
let enPlazo: () => unknown;
let buscar: (params: URLSearchParams) => unknown;
let api: ReturnType<typeof servir>;

function pintar(searchParams = "") {
  const onUrlUpdate = vi.fn();
  const Nuqs = withNuqsTestingAdapter({ searchParams, onUrlUpdate, hasMemory: true });
  render(
    <Nuqs>
      <EnPlazoView />
    </Nuqs>,
    { wrapper: conProveedores(crearQueryClientDePrueba()) },
  );
  /** Espera a que la query string de la pantalla sea esa: `nuqs` junta los cambios seguidos. */
  return (esperada: string) =>
    waitFor(() =>
      expect(decodeURIComponent(String(onUrlUpdate.mock.calls.at(-1)?.[0].searchParams ?? ""))).toBe(esperada),
    );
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
    .filter((titulo) => titulo !== "todas las que se ven");
const [SAP, REDES, OFIMATICA] = ITEMS.map((item) => item.titulo);

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-12-31T10:00:00+01:00"));
  h.modo = "anclado";
  h.seguir.mockClear();
  localStorage.clear();
  items = ITEMS;
  enPlazo = () => ({ items, total: items.length });
  buscar = (params) => {
    // Dos páginas, para comprobar que el texto sigue los cursores hasta el final.
    const segunda = params.has("cursor");
    return { items: [{ id_externo: segunda ? "c" : "b" }], has_more: !segunda, next_cursor: segunda ? null : "2" };
  };
  api = servir((ruta) => {
    const { pathname, searchParams } = new URL(ruta, "http://x");
    if (pathname.endsWith("/licitaciones/en-plazo")) return enPlazo();
    if (pathname.endsWith("/licitaciones/cursor")) return buscar(searchParams);
    if (pathname.endsWith("/meta/filters")) return { provincia: [{ nombre: "Huelva", ccaa: "Andalucía" }] };
    if (pathname.endsWith("/etiquetas")) return [{ id: 7, nombre: "Urgente", color: "#dc2626" }];
    const id = /\/licitaciones\/([^/]+)$/.exec(pathname)?.[1];
    return id ? { ...ITEMS.find((item) => item.id_externo === id), id_externo: id } : [];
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

  it("lo que no reconoce lo busca el servidor, en todas sus páginas", async () => {
    pintar("?q=campus");
    await titular(/^2 licitaciones abiertas/);
    expect(titulos()).toEqual([REDES, OFIMATICA]);
    const buscadas = pedidas(api, "/licitaciones/cursor");
    expect(buscadas).toHaveLength(2);
    expect(buscadas[0]).toMatch(/solo_abiertas=true&cierre_desde=2026-12-31&limit=500&q=campus/);
  });

  it("mientras busca no da una cuenta que aún no es la suya", async () => {
    const queCasan = buscar;
    let llega = () => {};
    buscar = (params) => new Promise((resolve) => (llega = () => resolve(queCasan(params))));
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
    await pulsar("Cierran en 7 días");
    await enUrl("cierre_hasta=2027-01-07");
    await pulsar("Score de 75 o más");
    await enUrl("cierre_hasta=2027-01-07&score_min=75");
    expect(await boton("Cierran en 7 días")).toHaveAttribute("aria-pressed", "true");
    expect(await boton("Score de 75 o más")).toHaveAttribute("aria-pressed", "true");
    await pulsar("Cierran en 7 días");
    await enUrl("score_min=75");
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

  it("un grupo largo enseña sus primeras y se pide entero", async () => {
    items = Array.from({ length: 9 }, (_, i) => licitacion({ id_externo: `l${i}`, ccaa: "Madrid" }));
    pintar("?grupo=ccaa");
    await titular(/^9 /);
    expect(titulos()).toHaveLength(5);
    await pulsar("Ver las 9");
    expect(titulos()).toHaveLength(9);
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
    expect(screen.queryByRole("button", { name: "Columnas" })).not.toBeInTheDocument();
    // Las columnas son fijas: ocultar una no haría nada a la vista.
    await pulsar("Menú de Importe");
    const menu = await screen.findByRole("dialog", { name: "Columna Importe" });
    expect(within(menu).queryByRole("button", { name: "Ocultar la columna" })).not.toBeInTheDocument();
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

  it("exporta lo que se ve, con todos sus filtros y en su orden", async () => {
    const descargar = vi.spyOn(seleccion, "descargarSeleccion").mockImplementation(() => undefined);
    pintar("?ccaa=Madrid&orden=importe.desc");
    await titular(/^2 /);
    fireEvent.click(screen.getAllByRole("button", { name: "Exportar la lista" })[0]);
    await waitFor(() => expect(descargar).toHaveBeenCalled());
    const [filas, nombre] = descargar.mock.calls[0];
    expect(filas.map((lic) => lic.id_externo)).toEqual(["b", "c"]);
    expect(nombre).toBe("licitaciones_en_plazo");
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

describe("EnPlazoView: cuando no hay lista", () => {
  it("vacía, ofrece quitar justo el filtro que la vacía y dice cuántas saldrían", async () => {
    const enUrl = pintar("?ccaa=Cataluña&tecnologia=MICROSOFT");
    expect(await screen.findByText("Ninguna licitación abierta cumple todo eso")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Avísame cuando salga una" })).toHaveAttribute(
      "href",
      `/mi-watchlist?prefill=${encodeURIComponent(JSON.stringify({ tecnologia: "MICROSOFT", ccaa: "Cataluña" }))}`,
    );
    expect(screen.getByRole("link", { name: "Buscar en las cerradas" })).toHaveAttribute(
      "href",
      `/detalle?${new URLSearchParams({ tecnologia: "MICROSOFT", ccaa: "Cataluña", historico: "1" })}`,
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
    expect(await boton("Quitar «que hablan de «campus»»", vacio)).toBeInTheDocument();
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

  it.each(["sin_tecnologia=SAP", "fecha_desde=2026-12-31&tecnologia=ORACLE"])(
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

  it("al pasar a las cerradas dice qué filtros se quedan", async () => {
    pintar("?ccaa=Madrid&score_min=75&cierre_hasta=2027-02-01");
    const aviso = "En las cerradas no se aplica el filtro de cierre ni Score.";
    const vacio = (await screen.findByText("Ninguna licitación abierta cumple todo eso")).parentElement!;
    expect(vacio).toHaveTextContent(aviso);
    await pulsar(/^Quitar «con Score de 75 o más»/, vacio);
    await titular(/^1 licitación/);
    expect(screen.getByText("En las cerradas no se aplica el filtro de cierre.")).toBeInTheDocument();
  });

  it("si falla lo dice y se reintenta", async () => {
    enPlazo = () => respuesta(503, { detail: "Base de datos ocupada" });
    pintar();
    expect(await screen.findByText("No hemos podido cargar las licitaciones en plazo")).toBeInTheDocument();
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
    fireEvent.change(screen.getByRole("combobox", { name: "Ordenar por" }), { target: { value: "importe.desc" } });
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

  it("volver de la ficha deja la lista donde estaba", async () => {
    pintar();
    await titular(/^3 /);
    const pantalla = () => screen.findByRole("region", { name: "Licitaciones en plazo" });
    fireEvent.scroll(await pantalla(), { target: { scrollTop: 900 } });
    await pulsar(REDES);
    await pulsar("volver");
    expect((await pantalla()).scrollTop).toBe(900);
  });

  it("la tarjeta dice la comunidad además del órgano", async () => {
    pintar();
    await titular(/^3 /);
    const tarjeta = screen.getByRole("checkbox", { name: `Seleccionar ${SAP}` }).closest("li");
    expect(tarjeta).toHaveTextContent("Cataluña");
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
});
