/**
 * La vista Competidores entera, contra el contrato de la API: las fixtures están
 * tipadas con los esquemas del OpenAPI, así que un campo que el backend renombre
 * deja de compilar aquí. Fija además que las dos acciones de una fila —abrir su
 * perfil y meterla en el cara a cara— llegan a donde tienen que llegar.
 */
import { describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

import type { Schemas } from "@/lib/api-types";
import { conProveedores } from "@/test/proveedores";

const { fetchWithAuth, apiGet } = vi.hoisted(() => ({ fetchWithAuth: vi.fn(), apiGet: vi.fn() }));
vi.mock("@/lib/api-client", async (importOriginal) => ({
  // `urlApi` es una función pura (arma la URL tipada): se usa la real.
  urlApi: (await importOriginal<typeof import("@/lib/api-client")>()).urlApi,
  fetchWithAuth,
  apiGet,
}));
vi.mock("@/lib/filters", () => ({
  useFilterParams: () => ({}),
  useFilters: () => ({ ccaas: [], setCcaas: vi.fn() }),
}));
vi.mock("@/hooks/use-organization", () => ({
  useActiveOrganizationId: () => 1,
  organizacionResuelta: () => true,
}));
// Se prueban en sus ficheros: aquí solo pedirían su propio estado de sesión.
vi.mock("@/components/seguir-boton", () => ({ SeguirBoton: () => null }));
vi.mock("@/components/export-popover", () => ({ ExportPopover: () => null }));
// El mapa es recharts: en jsdom solo añade ruido y tiempo.
vi.mock("@/components/charts/competitors-charts", () => ({ CompetidoresMapaChart: () => null }));

import CompetidoresView from "../_components/competidores-view";
import { ACME, BETA } from "./competidores-fixtures";

type CompetitorResult = Schemas["CompetitorResult"];

const COMPETIDORES: CompetitorResult = {
  competitors: [
    { ...ACME, empresa_id: 7, empresa_ids: [7, 8], es_agrupacion: true },
    { ...BETA, empresa_id: 9, nif: undefined, ofertas_medias: undefined, pct_monopolio: undefined },
  ],
  hhi: 1856,
  comparables: 20,
  pct_oferta_unica: 27,
  pct_pyme: 18,
  total_adjudicaciones: 25,
  total_empresas: 2,
  importe_total: 2_500_000,
  heatmap_ccaa: [{ empresa: "Acme Sistemas", ccaa: "Madrid", count: 6, importe: 600_000 }],
  estacionalidad: [{ mes: 12, count: 9, importe: 900_000 }],
  scatter_data: [],
  truncado: false,
  limite_filas: 5000,
};

const MOVIMIENTOS: Schemas["MovimientosVigiladasResult"] = {
  desde: "2026-09-09",
  dias: 30,
  empresas: [{ empresa_id: 9, nombre: "Beta Consulting", adjudicaciones: 1, importe: 90_000 }],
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

const pendiente = () => new Promise(() => {});

/** La URL con que se ha pedido el perfil de una empresa. */
async function perfilPedido(empresaId: number): Promise<URL> {
  const ruta = `/competitive/empresas/${empresaId}/perfil`;
  const buscar = () => fetchWithAuth.mock.calls.map(([url]) => String(url)).find((url) => url.includes(ruta));
  await waitFor(() => expect(buscar()).toBeDefined());
  return new URL(buscar()!, "http://localhost");
}

/** El ranking: el reparto de arriba tiene otro botón con el mismo nombre por empresa. */
const ranking = async () => within(await screen.findByRole("table", { name: /^Ranking de competidores/ }));

function renderVista(cambios: Partial<CompetitorResult> = {}) {
  fetchWithAuth.mockImplementation((url: string) => {
    if (url.includes("/analytics/competitors")) return Promise.resolve({ ...COMPETIDORES, ...cambios });
    if (url.includes("/contra-mi")) return Promise.resolve(CONTRA_MI);
    if (url.includes("/empresas/stats")) return Promise.resolve({ pct_importe: 99 });
    // El perfil se deja pendiente: lo que se comprueba es que se pide bien.
    return pendiente();
  });
  // Los bloques de mercado por segmento se quedan cargando: van en `competidores-mercado.test.tsx`.
  apiGet.mockImplementation((ruta: string) =>
    ruta.includes("/watchlist/movimientos") ? Promise.resolve(MOVIMIENTOS) : pendiente(),
  );
  render(<CompetidoresView />, { wrapper: conProveedores() });
}

describe("Competidores — la vista contra el contrato", () => {
  it("el titular suma las cuotas de la API, y por adjudicaciones cuenta contra el total del ámbito", async () => {
    renderVista();

    const titular = await screen.findByRole("heading", { level: 2, name: /se reparten/ });
    // 40 + 16: las cuotas que manda la API, no un recálculo sobre los importes.
    expect(titular).toHaveTextContent("2 empresas se reparten el 56% de los");
    expect(titular).toHaveTextContent("adjudicados en el ámbito");

    fireEvent.click(screen.getByRole("button", { name: "Adjudicaciones" }));
    // 10 + 4 de las 25 del ámbito: no de las 14 que suman las dos recibidas.
    expect(await screen.findByRole("heading", { level: 2, name: /se llevan/ })).toHaveTextContent(
      "2 empresas se llevan el 56% de las 25 adjudicaciones del ámbito",
    );
  });

  it("sin cobertura medida, «Oferta única» y las pymes se abstienen", async () => {
    renderVista();

    expect(await screen.findAllByText("sin cobertura medida del dato de origen")).toHaveLength(2);
    expect(screen.getByText("Adjudicaciones a pymes")).toBeInTheDocument();
    // Un 27 % o un 18 % sin denominador no se publican.
    expect(screen.queryByText("27,0%")).not.toBeInTheDocument();
    expect(screen.queryByText("18,0%")).not.toBeInTheDocument();
    // Y con el ámbito analizado entero no se avisa de ningún recorte.
    expect(screen.queryByText("Ámbito recortado")).not.toBeInTheDocument();
  });

  it("con cobertura suficiente publica «Oferta única», y dice que el ámbito está recortado", async () => {
    renderVista({ cobertura_ofertas_pct: 64, truncado: true });

    expect(await screen.findByText("27,0%")).toBeInTheDocument();
    expect(screen.getByText("Ámbito recortado")).toBeInTheDocument();
    expect(screen.getByText(/salen de las 5\.000 más recientes/)).toBeInTheDocument();
  });

  it("las pymes salen de las adjudicaciones que declaran el dato, y solo si son bastantes", async () => {
    // Ninguna lo declara: el 0 de `pct_pyme` es un hueco, no un mercado sin pymes.
    renderVista({ pct_pyme: 0, pct_pyme_declaradas: null, cobertura_pyme_pct: 0 });
    expect(await screen.findByText("solo 0,0% de las adjudicaciones traen el dato")).toBeInTheDocument();
    expect(screen.queryByText("0,0%")).not.toBeInTheDocument();
    cleanup();

    renderVista({ pct_pyme: 18, pct_pyme_declaradas: 31, cobertura_pyme_pct: 58 });
    expect(await screen.findByText("31,0%")).toBeInTheDocument();
    expect(screen.getByText("de las que dicen el tamaño de la empresa · cobertura 58,0%")).toBeInTheDocument();
    expect(screen.queryByText("18,0%")).not.toBeInTheDocument();
  });

  it("mientras carga no pinta un titular que luego cambia: el encabezado queda para el lector de pantalla", () => {
    renderVista();
    expect(screen.getByRole("heading", { level: 2, name: "Quién gana en el ámbito actual" })).toHaveClass("sr-only");
  });

  it("el perfil arranca abierto con la primera y pide todas sus identidades", async () => {
    renderVista();

    expect(await screen.findByRole("region", { name: "Perfil de Acme Sistemas" })).toBeInTheDocument();
    expect((await perfilPedido(7)).searchParams.get("empresa_ids")).toBe("7,8");
    // Y no se puede comparar consigo misma.
    expect(screen.getByRole("button", { name: "Comparar Acme Sistemas con el perfil abierto" })).toBeDisabled();
  });

  it("pulsar otra empresa en el ranking abre su perfil", async () => {
    renderVista();

    fireEvent.click((await ranking()).getByRole("button", { name: "Beta Consulting" }));

    expect(await screen.findByRole("region", { name: "Perfil de Beta Consulting" })).toBeInTheDocument();
    await perfilPedido(9);
  });

  it("abrir desde el ranking lleva el foco al perfil; cerrarlo lo devuelve a la fila", async () => {
    renderVista();

    const boton = (await ranking()).getByRole("button", { name: "Beta Consulting" });
    boton.focus();
    fireEvent.click(boton);
    await waitFor(() => expect(screen.getByRole("heading", { level: 2, name: "Beta Consulting" })).toHaveFocus());

    fireEvent.click(screen.getByRole("button", { name: "Cerrar perfil del competidor" }));
    await waitFor(() => expect(boton).toHaveFocus());
  });

  it("«Comparar» abre el cara a cara contra el perfil abierto, y «Quitar» lo cierra", async () => {
    renderVista();

    fireEvent.click(await screen.findByRole("button", { name: "Comparar Beta Consulting con el perfil abierto" }));

    const duelo = within(await screen.findByRole("table", { name: "Comparación de Acme Sistemas y Beta Consulting" }));
    const adjudicaciones = duelo.getByText("Adjudicaciones").closest("tr")!;
    expect(adjudicaciones).toHaveTextContent("10");
    expect(adjudicaciones).toHaveTextContent("4");
    // Beta no trae ofertas medias: se dice, no se pinta un cero.
    expect(duelo.getByText("Ofertas por expediente").closest("tr")).toHaveTextContent("sin dato");

    fireEvent.click(screen.getByRole("button", { name: "Quitar" }));
    expect(screen.queryByRole("table", { name: /^Comparación de/ })).not.toBeInTheDocument();
  });

  it("marca en el ranking las empresas que vigilas", async () => {
    renderVista();

    const tabla = await ranking();
    const fila = (nombre: string) => within(tabla.getByRole("button", { name: nombre }).closest("tr")!);
    expect(await fila("Beta Consulting").findByText("La vigilas")).toBeInTheDocument();
    expect(fila("Acme Sistemas").queryByText("La vigilas")).not.toBeInTheDocument();
  });

  it("«Tabla completa» devuelve las doce columnas, con las mismas dos acciones", async () => {
    renderVista();

    fireEvent.click(await screen.findByRole("button", { name: "Tabla completa" }));

    expect(await screen.findByRole("columnheader", { name: /NIF/ })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: /Contratos\/año/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Comparar Beta Consulting con el perfil abierto" })).toBeInTheDocument();
  });

  it("la búsqueda filtra el ranking pero no el titular ni el reparto", async () => {
    renderVista();

    const tabla = await ranking();
    const buscador = screen.getByRole("combobox", { name: "Buscar empresa o NIF" });
    expect(buscador.closest("[data-search-input]")).not.toBeNull(); // el que enfoca «/»
    fireEvent.change(buscador, { target: { value: "beta" } });

    await waitFor(() => expect(tabla.queryByRole("button", { name: "Acme Sistemas" })).not.toBeInTheDocument());
    expect(tabla.getByRole("button", { name: "Beta Consulting" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: /se reparten/ })).toHaveTextContent("el 56%");
    expect(screen.getByRole("button", { name: "Acme Sistemas" })).toBeInTheDocument();
  });
});
