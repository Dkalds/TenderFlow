/**
 * La vista Competidores entera, contra el contrato de la API: las fixtures están
 * tipadas con los esquemas del OpenAPI, así que un campo que el backend renombre
 * deja de compilar aquí. Lo que fija es el recorrido: qué se lee al entrar, y que
 * elegir una empresa en cualquier sitio la pone en el resumen y de ahí se llega a
 * su análisis.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

import type { Schemas } from "@/lib/api-types";
import { conAmbito } from "@/test/con-ambito";
import { conPantalla } from "@/test/pantalla";

const { fetchWithAuth, apiGet, ajustes } = vi.hoisted(() => ({
  fetchWithAuth: vi.fn(),
  apiGet: vi.fn(),
  ajustes: vi.fn(),
}));
vi.mock("@/lib/api-client", async (importOriginal) => ({
  // Lo que no pide nada (`urlApi`, `ApiError`) es lo real.
  ...(await importOriginal<typeof import("@/lib/api-client")>()),
  fetchWithAuth,
  apiGet,
}));
vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));
vi.mock("@/hooks/use-organization", () => ({
  useActiveOrganizationId: () => 1,
  useOrganizacionPersonal: () => false,
  organizacionResuelta: () => true,
}));
vi.mock("@/hooks/use-organization-settings", () => ({ useOrganizationSettings: ajustes }));
// Se prueban en sus ficheros: aquí solo pedirían su propio estado de sesión.
vi.mock("@/components/seguir-boton", () => ({ SeguirBoton: () => null }));
vi.mock("@/components/export-popover", () => ({ ExportPopover: () => null }));

import CompetidoresView from "../_components/competidores-view";
import type { CompetitorsData } from "../_hooks/competidores-types";
import { ACME, BETA, GAMMA, mercado, vencimiento } from "./competidores-fixtures";

const COMPETIDORES: Partial<CompetitorsData> = {
  competitors: [
    { ...ACME, empresa_id: 7, empresa_ids: [7, 8], es_agrupacion: true, anterior: { count: 4, importe: 300_000 } },
    { ...BETA, empresa_id: 9, pct_monopolio: undefined, anterior: { count: 9, importe: 900_000 } },
    GAMMA,
  ],
  heatmap_ccaa: [{ empresa: "Acme Sistemas", ccaa: "Madrid", count: 6, importe: 600_000 }],
};

const MOVIMIENTOS: Schemas["MovimientosVigiladasResult"] = {
  desde: "2026-09-09",
  dias: 30,
  empresas: [
    { empresa_id: 9, nombre: "Beta Consulting", adjudicaciones: 1, importe: 90_000 },
    { empresa_id: 99, nombre: "LEJANA SERVICIOS, S.L.", adjudicaciones: 0, importe: 0 },
  ],
  senales: [],
  senales_truncadas: false,
};

const CONTRA_MI: Schemas["BatallasContraMi"] = {
  empresa_key: "7",
  n: 0,
  ventana: "últimos 24 meses",
  sin_nif_propio: false,
  contradicciones: 0,
  claves: ["7"],
  batallas: [],
};

/** Las URL pedidas que contienen `ruta`, la última al final. */
const pedidas = (ruta: string) =>
  fetchWithAuth.mock.calls
    .map(([url]) => new URL(String(url), "http://localhost"))
    .filter((url) => url.pathname.includes(ruta));

const resumen = () => within(screen.getByRole("complementary", { name: "Resumen de la empresa elegida" }));
const tabla = () => within(screen.getByRole("region", { name: /empresas que ganan aquí/ }));
const titular = () =>
  within(screen.getByRole("region", { name: "El mapa de tu competencia" })).getByRole("heading", { level: 2 });
const titulo = (nombre: string) => resumen().findByRole("heading", { level: 3, name: nombre });

/** La pantalla con los datos ya puestos. */
async function abrir(cambios: Partial<CompetitorsData> = {}, ambito = "", antes = "un año antes") {
  fetchWithAuth.mockImplementation((url: string) => {
    if (url.includes("/analytics/competitors")) return Promise.resolve(mercado({ ...COMPETIDORES, ...cambios }));
    if (url.includes("/contra-mi")) return Promise.resolve(CONTRA_MI);
    if (url.includes("/empresas/stats")) return Promise.resolve({ pct_importe: 99 });
    if (url.includes("/renovaciones"))
      return Promise.resolve({
        items: [
          vencimiento({ licitacion_id: "L1", empresa_id: 7 }),
          vencimiento({
            licitacion_id: "L2",
            empresa_id: 50,
            empresa: "RIVALIA SERVICIOS, S.A.",
            organo_contratacion: "Renfe",
          }),
        ],
      });
    throw new Error(`Petición sin respuesta en el test: ${url}`);
  });
  render(<CompetidoresView />, { wrapper: conAmbito(ambito) });
  await screen.findByText(`El mercado crece un 25% y se reparte más que ${antes}.`);
}

beforeEach(() => {
  conPantalla(1440);
  ajustes.mockReturnValue({ data: { tecnologias: ["SAP", "MICROSOFT"] }, isPending: false });
  apiGet.mockResolvedValue(MOVIMIENTOS);
});

describe("al entrar", () => {
  it("las cuatro preguntas ya están contestadas, y pulsar una cambia el titular", async () => {
    await abrir();
    const preguntas = within(screen.getByRole("group", { name: "Qué quieres ver en el mapa" }));
    expect(preguntas.getAllByRole("button").map((b) => b.getAttribute("aria-pressed"))).toEqual([
      "true",
      "false",
      "false",
      "false",
    ]);
    // La parte de cada una es la de todo lo adjudicado, no la de las tres que vienen.
    expect(preguntas.getByRole("button", { name: /Quién manda/ })).toHaveTextContent("Acme, 40,0%Beta, 16,0%");
    expect(preguntas.getByRole("button", { name: /Quién crece/ })).toHaveTextContent("Gamma Redes, de 0 a 7");

    fireEvent.click(preguntas.getByRole("button", { name: /Quién crece/ }));
    expect(titular()).toHaveTextContent("Gamma Redes se dispara: de 0 a 7.");
    expect(titular()).toHaveTextContent("Beta cae: de 9 a 4.");
  });

  it("pide lo que vende la organización en los últimos doce meses, y se puede mirar otra cosa", async () => {
    await abrir();
    const [primera] = pedidas("/analytics/competitors");
    expect(primera.searchParams.get("tecnologia")).toBe("SAP,MICROSOFT");
    expect(primera.searchParams.get("fecha_desde")).not.toBeNull();

    const tecnologias = within(screen.getByRole("group", { name: "Tecnología" }));
    fireEvent.click(tecnologias.getByRole("button", { name: "SAP" }));
    await waitFor(() => expect(pedidas("/analytics/competitors").at(-1)!.searchParams.get("tecnologia")).toBe("SAP"));

    fireEvent.click(tecnologias.getByRole("button", { name: "Todo el mercado" }));
    await waitFor(() => expect(pedidas("/analytics/competitors").at(-1)!.searchParams.has("tecnologia")).toBe(false));
  });

  it("al volver del análisis sigue en la tecnología y el periodo que se miraban", async () => {
    const año = new Date().getFullYear() - 1;
    await abrir({}, `enfoque=SAP&periodo=${año}`, `en ${año - 1}`);
    const [primera] = pedidas("/analytics/competitors");
    expect(primera.searchParams.get("tecnologia")).toBe("SAP");
    expect(primera.searchParams.get("fecha_desde")).toBe(`${año}-01-01`);
  });

  it("por contratos, las partes y el puesto son los de contratos", async () => {
    await abrir();
    fireEvent.click(screen.getByRole("button", { name: "Contratos", pressed: false }));
    expect(titular()).toHaveTextContent("Acme es quien más gana: 10 contratos");
    // Gamma tiene menos importe que Beta y más contratos.
    fireEvent.click(tabla().getByRole("button", { name: "Gamma Redes" }));
    await titulo("Gamma Redes");
    expect(resumen().getByText(/N\.º 2 de 3 por contratos/)).toBeInTheDocument();
  });

  it("si ningún contrato publica su importe, mide por contratos y no ofrece otra cosa", async () => {
    const sinImporte = [ACME, BETA, GAMMA].map((e) => ({ ...e, importe: 0, cuota: 0 }));
    fetchWithAuth.mockResolvedValue(mercado({ competitors: sinImporte, importe_total: 0, anterior: null }));
    render(<CompetidoresView />, { wrapper: conAmbito("") });
    await titulo("Acme Sistemas");
    expect(titular()).toHaveTextContent("Acme es quien más gana: 10 contratos");
    expect(screen.queryByRole("group", { name: "Medir por" })).not.toBeInTheDocument();
    expect(resumen().getByText(/N\.º 1 de 3 por contratos/)).toBeInTheDocument();
    const mapa = within(await screen.findByRole("group", { name: /^Mapa de la competencia/ }));
    expect(mapa.getByRole("button", { name: /^Gamma Redes: 7 contratos/ })).toBeInTheDocument();
  });

  it("dice si el mercado analizado está recortado, y solo entonces", async () => {
    await abrir();
    expect(screen.queryByText("Ámbito recortado")).not.toBeInTheDocument();
  });

  it("con más contratos de los que se analizan, lo avisa", async () => {
    await abrir({ truncado: true, primera_fecha: "2020-03-04" });
    expect(screen.getByText("Ámbito recortado")).toBeInTheDocument();
    // No son los de los doce meses: se dice desde cuándo.
    fireEvent.click(screen.getByRole("button", { name: "Contratos", pressed: false }));
    expect(titular()).toHaveTextContent("Acme es quien más gana: 10 contratos desde el 4 mar 2020.");
    expect(screen.getByRole("columnheader", { name: "Desde el 4 mar 2020" })).toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "Últimos 12 meses" })).not.toBeInTheDocument();
  });

  it("si nadie publica importes, no dice que han ganado 0 €", async () => {
    const competitors = (COMPETIDORES.competitors ?? []).map((c) => ({ ...c, importe: 0, cuota: 0, importe_medio: 0 }));
    fetchWithAuth.mockResolvedValue(mercado({ ...COMPETIDORES, competitors, importe_total: 0, hhi: 0 }));
    render(<CompetidoresView />, { wrapper: conAmbito("") });
    expect(await screen.findByText(/sin importes publicados/)).toBeInTheDocument();
    const mapa = await screen.findByRole("button", { name: /^Acme: 10 contratos/ });
    for (const texto of [mapa.getAttribute("aria-label"), document.body.textContent])
      expect(texto).not.toMatch(/(^|\D)0\s€|(^|\D)0,0%/);
  });

  it("sin empresas lo dice y no deja un resumen vacío", async () => {
    fetchWithAuth.mockResolvedValue(mercado({ competitors: [], importe_total: 0, total_empresas: 0 }));
    render(<CompetidoresView />, { wrapper: conAmbito("") });
    expect(await screen.findByText("Nadie ha ganado contratos aquí.")).toBeInTheDocument();
    expect(screen.queryByRole("complementary")).not.toBeInTheDocument();
  });

  it("un fallo se dice y se puede reintentar", async () => {
    fetchWithAuth.mockRejectedValue(new Error("caído"));
    render(<CompetidoresView />, { wrapper: conAmbito("") });
    expect(await screen.findByText("No se pudieron cargar los competidores")).toBeInTheDocument();
    const antes = pedidas("/analytics/competitors").length;
    fireEvent.click(screen.getByRole("button", { name: /Reintentar/ }));
    await waitFor(() => expect(pedidas("/analytics/competitors").length).toBeGreaterThan(antes));
  });
});

describe("el resumen de una empresa", () => {
  it("arranca con la primera y lleva a su análisis con todas sus identidades y lo que se mira", async () => {
    await abrir();
    await titulo("Acme Sistemas");
    expect(resumen().getByText(/N\.º 1 de 3 por importe · 40,0% de cuota · suma 2 identidades/)).toBeInTheDocument();
    const href = resumen().getByRole("link", { name: "Ver análisis completo" }).getAttribute("href")!;
    const enlace = new URL(href, "http://localhost");
    expect(enlace.pathname).toBe("/competencia/empresa/7");
    // Lo que vende la organización no es el ámbito: como `tecnologia` lo heredarían las demás pantallas.
    expect(Object.fromEntries(enlace.searchParams)).toEqual({
      ids: "7,8",
      enfoque: "SAP,MICROSOFT",
      periodo: "12m",
    });
    // Lo suyo se pide con todas sus identidades.
    expect(pedidas("/renovaciones").map((url) => url.searchParams.get("empresa_ids"))).toContain("7,8");
  });

  it("una empresa se elige en la tabla, en el mapa o en las listas", async () => {
    await abrir();
    fireEvent.click(tabla().getByRole("button", { name: "Beta Consulting" }));
    const encabezado = await titulo("Beta Consulting");
    // Desde abajo, el foco va con ella.
    await waitFor(() => expect(encabezado).toHaveFocus());
    // Tres contratos comparables no dan una baja media.
    expect(resumen().getByText("Pocos datos")).toBeInTheDocument();

    const mapa = within(await screen.findByRole("group", { name: /^Mapa de la competencia/ }));
    const pais = mapa.getByRole("button", { name: /^Gamma Redes: 7 contratos/ });
    fireEvent.keyDown(pais, { key: "Enter" });
    await titulo("Gamma Redes");
    expect(pais).toHaveAttribute("aria-pressed", "true");

    const vencimientos = within(screen.getByRole("region", { name: "Lo que se les acaba" }));
    fireEvent.click(await vencimientos.findByRole("button", { name: "Acme" }));
    await titulo("Acme Sistemas");
    // Quien tiene el contrato y no está en el mapa lleva a su análisis.
    expect(vencimientos.getByRole("link", { name: "Rivalia Servicios" })).toHaveAttribute(
      "href",
      "/competencia/empresa/50",
    );
  });

  it("sin identidad en el maestro no promete un análisis ni manda a buscarla donde no está", async () => {
    await abrir();
    fireEvent.click(tabla().getByRole("button", { name: "Gamma Redes" }));
    await titulo("Gamma Redes");
    expect(resumen().getByText(/aún no está resuelta/)).toBeInTheDocument();
    expect(resumen().queryByRole("link")).not.toBeInTheDocument();
  });

  it("«Comparar» pide la otra, las pone frente a frente y se puede volver", async () => {
    await abrir();
    await titulo("Acme Sistemas");
    fireEvent.click(resumen().getByRole("button", { name: "Comparar" }));
    await titulo("¿Con quién comparas Acme?");

    fireEvent.click(tabla().getByRole("button", { name: "Beta Consulting" }));
    await titulo("Acme y Beta");
    const fila = (rotulo: string) => resumen().getByRole("rowheader", { name: rotulo }).closest("tr");
    expect(fila("Contratos")).toHaveTextContent("Contratos104");
    // Beta no trae el dato: se dice, no se pinta un cero.
    expect(fila("Gana sin rival")).toHaveTextContent("10,0%sin dato");

    fireEvent.click(resumen().getByRole("button", { name: "Dejar de comparar" }));
    await titulo("Acme Sistemas");
  });
});

describe("las que vigilas", () => {
  it("se marcan en la tabla, se eligen desde el mapa, y las de fuera llevan a su análisis", async () => {
    await abrir();
    expect(await tabla().findAllByText("La vigilas")).toHaveLength(1);
    const marco = within(screen.getByRole("region", { name: "El mapa de tu competencia" }));
    fireEvent.click(marco.getByRole("button", { name: "Beta" }));
    await titulo("Beta Consulting");
    expect(marco.getByText("Fuera del mapa:")).toBeInTheDocument();
    expect(marco.getByRole("link", { name: "Lejana Servicios" })).toHaveAttribute("href", "/competencia/empresa/99");
  });
});

describe("tu empresa en la tabla", () => {
  /** Los ajustes de la organización, con sus fichas del maestro. */
  const deLaCasa = (cambios: Partial<Schemas["OrganizationSettingsOut"]>) =>
    ajustes.mockReturnValue({ data: { tecnologias: ["SAP"], ...cambios }, isPending: false });
  const marcadas = () =>
    tabla()
      .getAllByRole("rowheader")
      .filter((fila) => within(fila).queryByText("Tu empresa"))
      .map((fila) => within(fila).getByRole("button").textContent);

  it("va señalada, también si es una de las identidades que suma la agrupación", async () => {
    deLaCasa({ empresas_propias: [8] });
    await abrir();
    expect(marcadas()).toEqual(["Acme Sistemas"]);
    expect(tabla().queryByText(/tu empresa/)).not.toBeInTheDocument();
  });

  it("sale con su puesto aunque vaya detrás de las primeras", async () => {
    deLaCasa({ empresas_propias: [120] });
    const otras = Array.from({ length: 20 }, (_, i) => ({
      ...BETA,
      nombre: `Empresa ${i + 1}`,
      empresa_id: 101 + i,
      importe: 1_000 - i,
    }));
    await abrir({ competitors: [...COMPETIDORES.competitors!, ...otras], total_empresas: 23 });
    expect(marcadas()).toEqual(["Empresa 20"]);
    expect(tabla().getAllByRole("rowheader")).toHaveLength(13);
    expect(tabla().getAllByRole("rowheader").at(-1)).toHaveTextContent(/^23Empresa 20/);
    expect(tabla().getByText("13 de 23 empresas")).toBeInTheDocument();
    fireEvent.click(tabla().getByRole("button", { name: "Ver las 23 empresas" }));
    expect(tabla().getAllByRole("rowheader")).toHaveLength(23);
    expect(tabla().getByRole("button", { name: "Ver solo las primeras" })).toBeInTheDocument();
    cleanup();

    // Con trece y la tuya la última ya se ven todas: no hay más que enseñar.
    deLaCasa({ empresas_propias: [110] });
    await abrir({ competitors: [...COMPETIDORES.competitors!, ...otras.slice(0, 10)], total_empresas: 13 });
    expect(tabla().getByText("13 de 13 empresas")).toBeInTheDocument();
    expect(tabla().queryByRole("button", { name: /^Ver las/ })).not.toBeInTheDocument();
  });

  it("mientras no se sabe cuál es, ni la señala ni dice que no esté", async () => {
    deLaCasa({});
    await abrir();
    expect(marcadas()).toEqual([]);
    expect(tabla().queryByText(/tu empresa/i)).not.toBeInTheDocument();
  });

  it("si falta el NIF, dice dónde se declara; si no está entre ellas, también lo dice", async () => {
    deLaCasa({ empresas_propias: [], sin_nif_propio: true });
    await abrir();
    expect(marcadas()).toEqual([]);
    expect(tabla().getByText(/Falta el NIF de tu empresa/)).toBeInTheDocument();
    expect(tabla().getByRole("link", { name: "Declararlo en Equipo › Empresa" })).toHaveAttribute(
      "href",
      "/equipo?tab=organizacion#nif",
    );
    cleanup();

    deLaCasa({ empresas_propias: [77], sin_nif_propio: false });
    await abrir();
    expect(marcadas()).toEqual([]);
    expect(tabla().getByText("No encontramos tu empresa entre ellas.")).toBeInTheDocument();
    cleanup();

    // Si la lista viene recortada puede estar más abajo: no se dice que no gane.
    await abrir({ total_empresas: 4321 });
    expect(tabla().getByText("Tu empresa no está entre las 3 mayores.")).toBeInTheDocument();
  });
});

describe("la tabla", () => {
  it("la búsqueda la filtra y no toca el titular; sin resultados se puede borrar", async () => {
    await abrir();
    const buscador = screen.getByRole("searchbox", { name: "Buscar empresa o NIF" });
    expect(buscador).toHaveAttribute("data-search-input"); // el que enfoca «/»
    fireEvent.change(buscador, { target: { value: "B22222222" } });
    expect(tabla().getAllByRole("rowheader")).toHaveLength(1);
    expect(tabla().getByRole("button", { name: "Beta Consulting" })).toBeInTheDocument();
    expect(titular()).toHaveTextContent("Acme se lleva");

    fireEvent.change(buscador, { target: { value: "zzz" } });
    expect(tabla().getByText("Ninguna de las 3 se llama así.")).toBeInTheDocument();
    fireEvent.click(tabla().getByRole("button", { name: "Borrar la búsqueda" }));
    expect(tabla().getAllByRole("rowheader")).toHaveLength(3);
    expect(buscador).toHaveFocus();
  });

  it("una columna ordena, y lo dice", async () => {
    await abrir();
    fireEvent.click(tabla().getByRole("button", { name: "Contratos" }));
    expect(tabla().getByRole("columnheader", { name: "Contratos" })).toHaveAttribute("aria-sort", "descending");
    expect(
      tabla()
        .getAllByRole("rowheader")
        .map((th) => within(th).getByRole("button").textContent),
    ).toEqual(["Acme Sistemas", "Gamma Redes", "Beta Consulting"]);

    // En el móvil las cabeceras no se ven: el sentido se cambia al lado del desplegable.
    fireEvent.click(tabla().getByRole("button", { name: "Invertir el orden, ahora descendente" }));
    expect(tabla().getByRole("columnheader", { name: "Contratos" })).toHaveAttribute("aria-sort", "ascending");
  });
});

it("con pocos contratos no dice que un sitio esté concentrado", async () => {
  const sitio = {
    dimension: "ccaa" as const,
    importe: 1,
    comparables: 0,
    baja_media: null,
    lideres: [],
    hhi: 9_000,
  };
  await abrir({
    segmentos: [
      { ...sitio, valor: "Madrid", nombre: "Madrid", count: 10 },
      { ...sitio, valor: "La Rioja", nombre: "La Rioja", count: 9 },
    ],
  });
  const fila = (nombre: RegExp) => screen.getByRole("rowheader", { name: nombre }).closest("tr")!;
  expect(within(fila(/^Madrid/)).getByText("Concentrado")).toBeInTheDocument();
  expect(fila(/^La Rioja/)).not.toHaveTextContent(/concentrado/i);
  // El reparto y la baja, los dos sin base.
  expect(within(fila(/^La Rioja/)).getAllByText("pocos datos")).toHaveLength(2);
});

it("con fechas en el ámbito mandan esas, y el periodo no se elige aquí", async () => {
  fetchWithAuth.mockResolvedValue(mercado(COMPETIDORES));
  render(<CompetidoresView />, { wrapper: conAmbito("fecha_desde=2026-02-01") });
  await titulo("Acme Sistemas");
  expect(pedidas("/analytics/competitors")[0].searchParams.get("fecha_desde")).toBe("2026-02-01");
  expect(screen.queryByRole("combobox", { name: "Periodo" })).not.toBeInTheDocument();
});
