/**
 * Órganos: los que sigue el equipo, todos los que hay y cómo se reparte el mercado. La
 * API de estos tests contesta con los fixtures de contrato.
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { withNuqsTestingAdapter } from "nuqs/adapters/testing";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import OrganosPage from "@/app/(dashboard)/organos/page";
import type { PuntoMapaOrgano } from "@/components/charts/organos-charts";
import type { Cuenta, CuentasResumen } from "@/hooks/use-cuentas";
import type { OrganoFila } from "@/hooks/use-organos";
import type { ApiGetResult } from "@/lib/api-client";
import { registrarEvento } from "@/lib/analytics";
import { useFilters } from "@/lib/filters";
import { useOrganizationStore } from "@/lib/organization-store";
import { diaISOEnDias, formatDate } from "@/lib/utils";
import { respuestaDeContrato } from "@/test/contrato";
import { irA, router } from "@/test/navegacion-superficial";
import { conProveedores } from "@/test/proveedores";
import { escrituras, pedidas, respuesta, servir } from "@/test/respuesta-api";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));
vi.mock("@/lib/toast", () => ({ toast: Object.assign(vi.fn(), { error: vi.fn(), success: vi.fn() }) }));
vi.mock("@/lib/analytics", () => ({ registrarEvento: vi.fn() }));

const claseDe = (punto: PuntoMapaOrgano) => (punto.seleccionado ? "elegido" : punto.seguido ? "seguido" : "resto");
// jsdom no mide, y Recharts sin medida no dibuja: un botón por punto, con cómo se pintaría.
vi.mock("@/components/charts/organos-charts", () => ({
  OrganosMapaChart: ({ puntos, onOrganoClick }: { puntos: PuntoMapaOrgano[]; onOrganoClick: (o: string) => void }) =>
    puntos.map((punto) => (
      <button key={punto.organo} type="button" data-punto={claseDe(punto)} onClick={() => onOrganoClick(punto.organo)}>
        {punto.organo}
      </button>
    )),
}));

const estrecha = window.matchMedia;
const MADRID = "Organismo Autónomo Informática del Ayuntamiento de Madrid";
const AENA = "Aena. Consejo de Administración";

let cuentas: Cuenta[];
let resumen: CuentasResumen | null;
let lista: ApiGetResult<"/api/v1/organos">;
let reparto: ApiGetResult<"/api/v1/organos/reparto">;
/** Con ella, lo siguiente que se pida de los órganos se queda sin contestar. */
let calla: boolean;

/** Lo que hace la barra de ámbito, que vive fuera de la página. */
function Filtrar() {
  const { setCcaas } = useFilters();
  return <button onClick={() => setCcaas(["Madrid"])}>Filtrar</button>;
}

function pintar(url = "/organos", { ancha = false, rol = "owner" } = {}) {
  if (ancha) vi.spyOn(window, "matchMedia").mockImplementation((media) => ({ ...estrecha(media), matches: true }));
  irA(url);
  const fetchMock = servir(
    (pedida, metodo) => {
      const ruta = pedida.split("?")[0].replace("/api/v1", "");
      if (metodo === "DELETE") return respuesta(204);
      if (calla && ruta.startsWith("/organos")) return new Promise(() => {});
      if (ruta === "/cuentas") return cuentas;
      if (ruta === "/cuentas/resumen") return resumen ?? respuesta(500, { detail: "No" });
      if (ruta === "/organos") return lista;
      if (ruta === "/organos/reparto") return reparto;
      if (ruta === "/etiquetas/por-objeto") {
        return { por_objeto: { "7": [{ id: 1, nombre: "Cliente", color: "#0a7f6b" }] } };
      }
      return respuesta(404, {});
    },
    [{ id: 21, is_personal: false, name: "Equipo", role: rol, created_at: "2026-09-01T10:00:00Z" }],
  );
  const Proveedores = conProveedores();
  const Nuqs = withNuqsTestingAdapter({ searchParams: url.split("?")[1], hasMemory: true });
  render(<OrganosPage />, {
    wrapper: ({ children }) => (
      <Nuqs>
        <Proveedores>
          <Filtrar />
          {children}
        </Proveedores>
      </Nuqs>
    ),
  });
  return fetchMock;
}

const pestana = (nombre: RegExp) => screen.getByRole("tab", { name: nombre });
const filaDe = async (nombre: string) =>
  within((await screen.findByRole("rowheader", { name: new RegExp(nombre) })).closest("tr")!);
const query = () => Object.fromEntries(new URLSearchParams(window.location.search));

beforeEach(() => {
  useOrganizationStore.setState({ activeOrganizationId: 21 });
  cuentas = respuestaDeContrato("/api/v1/cuentas");
  resumen = respuestaDeContrato("/api/v1/cuentas/resumen");
  Object.assign(resumen.filas![0], {
    plazos: [diaISOEnDias(7), diaISOEnDias(40)],
    fechas_fin: [diaISOEnDias(90)],
    ultima: { id_externo: "2026/9", titulo: "Mantenimiento de la sede electrónica", fecha: "2026-12-18" },
  });
  lista = respuestaDeContrato("/api/v1/organos");
  reparto = respuestaDeContrato("/api/v1/organos/reparto");
  calla = false;
});
afterEach(() => {
  vi.restoreAllMocks();
  useOrganizationStore.setState({ activeOrganizationId: null });
});

describe("Seguidos", () => {
  it("cada cliente dice qué tiene abierto, qué le vence y lo último que ha publicado", async () => {
    pintar();
    const fila = await filaDe("Ayuntamiento de Madrid");
    expect(fila.getByRole("link", { name: "Ayuntamiento de Madrid" })).toHaveAttribute(
      "href",
      "/organos/ficha?cuenta=7",
    );
    expect(fila.getByText("2 órganos")).toBeInTheDocument();
    expect(await fila.findByText("Cliente")).toBeInTheDocument();
    expect(fila.getAllByRole("cell").map((celda) => celda.textContent)).toEqual(
      expect.arrayContaining([expect.stringMatching(/^3/), expect.stringMatching(/^2/)]),
    );
    expect(
      fila.getByRole("img", {
        name: `Próximo cierre, ${formatDate(diaISOEnDias(7))}; próximo vencimiento, ${formatDate(diaISOEnDias(90))}`,
      }),
    ).toBeInTheDocument();
    expect(fila.getByRole("link", { name: "Mantenimiento de la sede electrónica" })).toBeInTheDocument();
    expect(pestana(/Seguidos 1/)).toHaveAttribute("aria-selected", "true");
  });

  it("un cliente sin fechas a la vista lo dice", async () => {
    Object.assign(resumen!.filas![0], { plazos: [], fechas_fin: [], ultima: null });
    pintar();
    const fila = await filaDe("Ayuntamiento de Madrid");
    expect(fila.getByRole("img", { name: "Nada cierra ni vence en los próximos 12 meses" })).toBeInTheDocument();
  });

  it("primero el que ha publicado hace menos", async () => {
    cuentas.push({ ...cuentas[0], id: 8, nombre: "Navantia", organos: [cuentas[0].organos![0]] });
    resumen!.filas!.push({
      ...resumen!.filas![0],
      cuenta_id: 8,
      ultima: { id_externo: "2026/10", titulo: "Qualtrics", fecha: "2026-12-23" },
    });
    pintar();
    await filaDe("Navantia");
    const nombres = screen.getAllByRole("rowheader").map((celda) => within(celda).getByRole("link").textContent);
    expect(nombres).toEqual(["Navantia", "Ayuntamiento de Madrid"]);
  });

  it("sin el resumen, la lista sigue ahí con sus cifras por saber", async () => {
    resumen = null;
    pintar();
    const fila = await filaDe("Ayuntamiento de Madrid");
    expect(fila.getAllByText("—").length).toBeGreaterThanOrEqual(2);
    expect(screen.getByRole("alert")).toHaveTextContent("No se pudieron cargar las cifras");
  });

  it("cuántos órganos hay solo se dice si es el total: aquí el ámbito no se ve", async () => {
    pintar();
    await filaDe("Ayuntamiento de Madrid");
    expect(await screen.findByRole("tab", { name: "Todos 4866" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Filtrar" }));
    expect(await screen.findByRole("tab", { name: "Todos" })).toBeInTheDocument();
    expect(screen.getByRole("searchbox")).toHaveAttribute("placeholder", "Busca un órgano");
    fireEvent.click(pestana(/Todos/));
    expect(await screen.findByRole("tab", { name: "Todos 4866" })).toBeInTheDocument();
  });

  it("dejar de seguir desde aquí es dejar al cliente entero", async () => {
    const fetchMock = pintar();
    const fila = await filaDe("Ayuntamiento de Madrid");
    fireEvent.click(await fila.findByRole("button", { name: "Siguiendo a Ayuntamiento de Madrid" }));
    await waitFor(() =>
      expect(escrituras(fetchMock)).toContainEqual(["DELETE", expect.stringMatching(/\/cuentas\/7\?/), undefined]),
    );
  });

  it("quien no sigue a ninguno tiene a mano la lista completa", async () => {
    cuentas = [];
    pintar();
    fireEvent.click(await screen.findByRole("button", { name: "Ver todos los órganos" }));
    expect(pestana(/Todos/)).toHaveAttribute("aria-selected", "true");
    expect(await filaDe(AENA)).toBeDefined();
    expect(router.push).not.toHaveBeenCalled();
  });

  it("a quien solo lee no le pide que siga a ninguno", async () => {
    cuentas = [];
    pintar("/organos", { rol: "viewer" });
    expect(await screen.findByText("Tu equipo todavía no sigue ningún órgano")).toBeInTheDocument();
    expect(screen.queryByText(/Sigue a uno/)).toBeNull();
  });
});

it.each([
  ["Seguidos", "/organos", "Ayuntamiento de Madrid"],
  ["Todos", "/organos?vista=todos", AENA],
])("%s dice que las fechas de fin son estimadas", async (_vista, url, nombre) => {
  pintar(url);
  await filaDe(nombre);
  expect(screen.getByText(/La mayoría de las fechas de fin se estiman/)).toBeInTheDocument();
});

describe("Todos", () => {
  it("se ordena por la columna que se pulsa, y al repetir, al revés", async () => {
    const fetchMock = pintar("/organos?vista=todos");
    await filaDe(AENA);
    const cabecera = (nombre: string) => screen.getByRole("columnheader", { name: nombre });
    expect(cabecera("Licitaciones")).toHaveAttribute("aria-sort", "descending");

    fireEvent.click(within(cabecera("Importe")).getByRole("button"));
    expect(cabecera("Importe")).toHaveAttribute("aria-sort", "descending");
    expect(cabecera("Licitaciones")).toHaveAttribute("aria-sort", "none");
    await waitFor(() => expect(pedidas(fetchMock, "orden=importe").at(-1)).toContain("desc=true"));

    fireEvent.click(within(cabecera("Importe")).getByRole("button"));
    expect(cabecera("Importe")).toHaveAttribute("aria-sort", "ascending");
    await waitFor(() => expect(pedidas(fetchMock, "orden=importe").at(-1)).toContain("desc=false"));

    fireEvent.click(within(cabecera("Órgano")).getByRole("button"));
    expect(cabecera("Órgano")).toHaveAttribute("aria-sort", "ascending");
  });

  it("dice cuántos hay y pide los siguientes", async () => {
    const fetchMock = pintar("/organos?vista=todos");
    expect(await screen.findByText("2 de 4866 órganos")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Mostrar más" }));
    await waitFor(() => expect(pedidas(fetchMock, "offset=50")).toHaveLength(1));
  });

  it("buscar desde cualquier pestaña trae aquí, y salir de la pestaña deja la búsqueda", async () => {
    const fetchMock = pintar();
    await filaDe("Ayuntamiento de Madrid");
    fireEvent.change(screen.getByRole("searchbox", { name: "Buscar un órgano" }), { target: { value: "aena" } });
    await filaDe(AENA);
    expect(pestana(/Todos/)).toHaveAttribute("aria-selected", "true");
    expect(query()).toEqual({ vista: "todos", organo_q: "aena" });
    expect(pedidas(fetchMock, "/organos?").at(-1)).toContain("organo_q=aena");
    expect(registrarEvento).toHaveBeenCalledWith("espacio_abierto", {
      espacio: "organos",
      origen: "conmutador",
      vista: "todos",
    });

    fireEvent.click(pestana(/Reparto/));
    expect(query()).toEqual({ vista: "reparto" });
    expect(screen.getByRole("searchbox")).toHaveValue("");
  });

  it("si nadie se llama así, ofrece quitar la búsqueda", async () => {
    lista = { ...lista, items: [], total: 0 };
    pintar("/organos?vista=todos&organo_q=aenna");
    expect(await screen.findByText("Ningún órgano se llama «aenna»")).toBeInTheDocument();
    lista = respuestaDeContrato("/api/v1/organos");
    fireEvent.click(screen.getByRole("button", { name: "Quitar la búsqueda" }));
    await filaDe(AENA);
    expect(query()).toEqual({ vista: "todos" });
  });

  it("mientras busca otro nombre no dice que no exista", async () => {
    lista = { ...lista, items: [], total: 0 };
    pintar("/organos?vista=todos&organo_q=aenna");
    await screen.findByText("Ningún órgano se llama «aenna»");
    calla = true;
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "aena" } });
    await waitFor(() => expect(query()).toEqual({ vista: "todos", organo_q: "aena" }));
    expect(screen.queryByText(/Ningún órgano/)).toBeNull();
  });

  it("con filtros puestos, que no salga no es que no exista", async () => {
    lista = { ...lista, items: [], total: 0 };
    pintar("/organos?vista=todos&organo_q=aena&ccaa=Madrid");
    expect(await screen.findByText("Con estos filtros, ningún órgano se llama «aena»")).toBeInTheDocument();
  });

  it("dejar de seguir un órgano de un cliente con varios no toca los demás", async () => {
    lista.items![0] = { ...lista.items![0], organo: MADRID, organo_norm: cuentas[0].organos![1].organo_norm };
    const fetchMock = pintar("/organos?vista=todos");
    const fila = await filaDe(MADRID);
    expect(fila.getByText(/dentro de Ayuntamiento de Madrid/)).toBeInTheDocument();
    fireEvent.click(fila.getByRole("button", { name: `Siguiendo a ${MADRID}` }));
    await waitFor(() =>
      expect(escrituras(fetchMock)).toEqual([
        ["DELETE", expect.stringMatching(/\/cuentas\/7\/organos\/71\?/), undefined],
      ]),
    );
  });

  it("se exporta desde aquí", async () => {
    pintar("/organos?vista=todos");
    await filaDe(AENA);
    expect(screen.getByRole("button", { name: "Exportar órganos" })).toBeInTheDocument();
  });
});

describe("Reparto del mercado", () => {
  const organo = (cambios: Partial<OrganoFila>): OrganoFila => ({ ...lista.items![0], ...cambios });
  const elegido = () => within(screen.getByRole("region", { name: "Órgano elegido" }));

  it("la medida cambia el titular y la rejilla", async () => {
    pintar("/organos?vista=reparto");
    expect(
      await screen.findByText("Los 10 órganos que más publican reúnen el 17% de las licitaciones."),
    ).toBeInTheDocument();
    expect(screen.getByText("Los otros 4856, el 83%")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Importe" }));
    expect(screen.getByText("Los 10 órganos con más importe reúnen el 54% del importe publicado.")).toBeInTheDocument();
    expect(screen.getByText("Cada casilla es el 1% del importe")).toBeInTheDocument();
  });

  it.each(["reparto", "todos"])("en %s dice qué no cuenta, que la barra de ámbito sí", async (vista) => {
    pintar(`/organos?vista=${vista}`);
    expect(await screen.findByText(/listas de contratos ya celebrados/)).toBeInTheDocument();
  });

  it("al cambiar un filtro, las cifras de antes se ven atenuadas", async () => {
    pintar("/organos?vista=reparto");
    const titular = await screen.findByText(/^Los 10 órganos que más publican/);
    expect(titular.closest("[aria-busy]")).toBeNull();
    calla = true;
    fireEvent.click(screen.getByRole("button", { name: "Filtrar" }));
    await waitFor(() => expect(titular.closest("[aria-busy=true]")).not.toBeNull());
  });

  it("con diez órganos o menos no hay concentración que contar", async () => {
    reparto = { ...reparto, organos: 3, top10_licitaciones: 100, top10_importe: 100 };
    pintar("/organos?vista=reparto");
    expect(await screen.findByText("Solo publican 3 órganos con estos filtros.")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Concentración" })).toBeNull();
  });

  it("el mapa destaca los que sigues, y el panel es del punto que se pulsa", async () => {
    lista.items = [
      organo({}),
      organo({ organo: MADRID, organo_norm: cuentas[0].organos![1].organo_norm, licitaciones: 80, importe: 9e6 }),
      organo({ organo: "RTVE", organo_norm: "rtve", licitaciones: 60, importe: 7e6 }),
    ];
    pintar("/organos?vista=reparto", { ancha: true });
    const punto = (nombre: string) => screen.findByRole("button", { name: nombre });
    await waitFor(async () => expect(await punto(MADRID)).toHaveAttribute("data-punto", "seguido"));
    expect(await punto(AENA)).toHaveAttribute("data-punto", "elegido");
    expect(await punto("RTVE")).toHaveAttribute("data-punto", "resto");

    fireEvent.click(await punto("RTVE"));
    expect(elegido().getByRole("link", { name: "RTVE" })).toHaveAttribute("href", "/organos/ficha?organo=RTVE");
    expect(elegido().getByText("60")).toBeInTheDocument();
    expect(elegido().getByText(/La mayoría de las fechas de fin se estiman/)).toBeInTheDocument();
    expect(screen.getByText(/la mediana de los que se ven, 80 licitaciones/)).toBeInTheDocument();
    expect(await punto("RTVE")).toHaveAttribute("data-punto", "elegido");

    // El mismo recorrido con el teclado.
    fireEvent.click(elegido().getByRole("button", { name: "Anterior" }));
    expect(elegido().getByRole("link", { name: MADRID })).toBeInTheDocument();
  });

  it("dice qué órganos no salen en el mapa por no tener importe", async () => {
    pintar("/organos?vista=reparto", { ancha: true });
    expect(await screen.findByText("1 órgano sin importe publicado no sale en el mapa")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Ayuntamiento de Soria" })).toBeNull();
  });

  it("dice cuántos quedan debajo de otro con las mismas cifras", async () => {
    const iguales = ["RTVE", "Renfe", "Adif"].map((nombre) =>
      organo({ organo: nombre, organo_norm: nombre.toLowerCase(), licitaciones: 1, importe: 7e6 }),
    );
    lista.items = [organo({}), ...iguales];
    pintar("/organos?vista=reparto", { ancha: true });
    expect(await screen.findByText(/^2 órganos quedan debajo de otros con las mismas cifras/)).toBeInTheDocument();
    expect(screen.getByText(/la mediana de los que se ven, 1 licitación y/)).toBeInTheDocument();
  });
});
