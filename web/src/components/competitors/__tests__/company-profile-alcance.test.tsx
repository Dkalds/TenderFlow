/**
 * El alcance del análisis: qué manda la ficha al servidor con el ámbito de la barra y
 * con todo el histórico, y que los dos viajan en la URL. Los bloques con test propio
 * van con dobles: aquí importa lo que se pide, no cómo se pinta.
 */
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";

import { conAmbito } from "@/test/con-ambito";

const { fetchWithAuth } = vi.hoisted(() => ({ fetchWithAuth: vi.fn() }));
vi.mock("@/lib/api-client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api-client")>()),
  fetchWithAuth,
}));
vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));
vi.mock("@/lib/analytics", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/analytics")>()),
  registrarEvento: vi.fn(),
}));
vi.mock("@/components/seguir-boton", () => ({ SeguirBoton: () => null }));
vi.mock("@/components/competitors/company-awards", () => ({
  CompanyAwards: ({ scopeQuery, organo }: { scopeQuery: string; organo: string }) => (
    <p data-testid="adjudicaciones" data-organo={organo}>
      {scopeQuery}
    </p>
  ),
}));
vi.mock("@/components/competitors/company-identidad", () => ({
  CompanyIdentidad: ({ empresaIds }: { empresaIds: number[] }) => <p>{`identidad con ${empresaIds.join(",")}`}</p>,
}));
vi.mock("@/components/competitors/company-contra-mi", () => ({
  CompanyContraMi: ({ empresaIds, empresaKey }: { empresaIds: number[]; empresaKey: string }) => (
    <p>{`contra mí de ${empresaKey} con ${empresaIds.join(",")}`}</p>
  ),
}));

import { CompanyProfile } from "../company-profile";
// El perfil entra por `next/dynamic`: ya cargado, ningún test paga la primera carga.
import "../company-perfil";
import { PERFIL, reparto } from "./perfil-fixture";

const TODO_SU_HISTORICO = "Todo su histórico, sin tu ámbito";

async function renderFicha({
  search = "",
  groupIds,
  contratos = 12,
}: { search?: string; groupIds?: number[]; contratos?: number } = {}) {
  const perfil = {
    ...PERFIL,
    totales: { ...PERFIL.totales, contratos },
    organos_principales: [reparto("Aena", { contratos: 9, importe: 300_000 }), reparto("Renfe")],
  };
  fetchWithAuth.mockImplementation(async (url: string) => (url.includes("/perfil") ? perfil : { total: 0, items: [] }));
  const onUrlUpdate = vi.fn();
  render(<CompanyProfile empresaId={7} groupIds={groupIds} />, {
    wrapper: conAmbito(search, undefined, { onUrlUpdate, hasMemory: true }),
  });
  await screen.findByRole("heading", { level: 1, name: "Ejemplo Digital" });
  await screen.findByRole("combobox", { name: "Periodo" });
  return { onUrlUpdate };
}

/** Parámetros de cada petición a `ruta`, en el orden en que salieron. */
const peticiones = (ruta: string): URLSearchParams[] =>
  fetchWithAuth.mock.calls
    .map(([url]) => new URL(url as string, "http://x"))
    .filter((url) => url.pathname.includes(ruta))
    .map((url) => url.searchParams);
const peticionesPerfil = () => peticiones("/perfil");

const periodo = () => screen.getByRole("combobox", { name: "Periodo" });

async function elegirPeriodo(nombre: string) {
  fireEvent.click(periodo());
  fireEvent.click(await screen.findByRole("option", { name: nombre }));
}

/** Lo que vuelve a pedir la ficha al cambiar de alcance. */
async function segundaPeticion() {
  await waitFor(() => expect(peticionesPerfil()).toHaveLength(2));
  return peticionesPerfil()[1];
}

describe("CompanyProfile · alcance", () => {
  it("por defecto aplica el ámbito de la barra, lo dice y deja elegir periodo", async () => {
    await renderFicha({ search: "?ccaa=Madrid&tecnologia=SAP" });

    const [primera] = peticionesPerfil();
    expect(primera.get("ccaa")).toBe("Madrid");
    expect(primera.get("tecnologia")).toBe("SAP");
    expect(primera.has("fecha_desde")).toBe(false);
    // Lo que se le acaba, con el mismo ámbito.
    expect(peticiones("/renovaciones")[0].get("tecnologia")).toBe("SAP");
    expect(screen.getByText("Solo cuenta lo que entra en los filtros de tu ámbito.")).toBeInTheDocument();
    // El título de la ruta solo lleva el número: la ficha pone el nombre.
    expect(document.title).toBe("Ejemplo Digital | Outvey");

    expect(periodo()).toHaveTextContent("Todos los años");
    await elegirPeriodo("Últimos 12 meses");
    expect((await segundaPeticion()).has("fecha_desde")).toBe(true);
  });

  it("todo el histórico pide la actividad entera, lo dice y lo deja en la URL", async () => {
    const { onUrlUpdate } = await renderFicha({ search: "?ccaa=Madrid&tecnologia=SAP&fecha_desde=2025-01-01" });
    // Con fechas en la barra, la ficha arranca con esas.
    expect(peticionesPerfil()[0].get("fecha_desde")).toBe("2025-01-01");
    expect(periodo()).toHaveTextContent("Las fechas del ámbito");

    await elegirPeriodo(TODO_SU_HISTORICO);
    const historico = await segundaPeticion();
    for (const clave of ["ccaa", "tecnologia", "importe_min", "fecha_desde", "fecha_hasta"]) {
      expect(historico.has(clave)).toBe(false);
    }
    // La barra sigue enseñando sus filtros: la ficha tiene que decir que no los usa.
    expect(await screen.findByText(/sin los filtros del ámbito ni fechas/)).toBeInTheDocument();

    await waitFor(() => expect(onUrlUpdate).toHaveBeenCalled());
    const url = onUrlUpdate.mock.calls.at(-1)![0].searchParams as URLSearchParams;
    expect(url.get("alcance")).toBe("historico");
    // El ámbito global no se toca: sigue ahí para el resto de pantallas.
    expect(url.get("ccaa")).toBe("Madrid");
  });

  it("un enlace con ?alcance=historico entra ya en el histórico", async () => {
    await renderFicha({ search: "?ccaa=Madrid&alcance=historico" });
    expect(peticionesPerfil()).toHaveLength(1);
    expect(peticionesPerfil()[0].has("ccaa")).toBe(false);
    expect(peticiones("/renovaciones")[0].has("ccaa")).toBe(false);
    expect(periodo()).toHaveTextContent(TODO_SU_HISTORICO);
  });

  it("un enlace con un periodo lo abre", async () => {
    await renderFicha({ search: "?periodo=12m" });
    expect(peticionesPerfil()[0].has("fecha_desde")).toBe(true);
    expect(periodo()).toHaveTextContent("Últimos 12 meses");
  });

  it("las tecnologías que se miraban en Competencia cuentan, se dicen y se pueden quitar", async () => {
    const { onUrlUpdate } = await renderFicha({ search: "?enfoque=SAP,MICROSOFT" });
    expect(peticionesPerfil()[0].get("tecnologia")).toBe("SAP,MICROSOFT");
    expect(peticiones("/renovaciones")[0].get("tecnologia")).toBe("SAP,MICROSOFT");
    expect(screen.getByText(/^Solo cuenta lo de SAP y Microsoft, lo que mirabas en Competencia\./)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Ver todas" }));
    expect((await segundaPeticion()).has("tecnologia")).toBe(false);
    // Nunca fueron del ámbito: las demás pantallas no las heredan.
    await waitFor(() => expect(onUrlUpdate).toHaveBeenCalled());
    expect(onUrlUpdate.mock.calls.at(-1)![0].searchParams.toString()).toBe("");
  });

  it("desde «Todo el mercado» no acota nada, y el botón de volver lo conserva", async () => {
    await renderFicha({ search: "?enfoque=*" });
    expect(peticionesPerfil()[0].has("tecnologia")).toBe(false);
    expect(screen.queryByText(/lo que mirabas en Competencia/)).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Competencia" })).toHaveAttribute(
      "href",
      "/competencia?vista=competidores&enfoque=*",
    );
  });

  it("si el ámbito ya no incluye ese enfoque, manda el ámbito", async () => {
    await renderFicha({ search: "?enfoque=SAP&tecnologia=ORACLE" });
    expect(peticionesPerfil()[0].get("tecnologia")).toBe("ORACLE");
    expect(screen.getByText("Solo cuenta lo que entra en los filtros de tu ámbito.")).toBeInTheDocument();
  });

  it("el enfoque se suma a los demás filtros del ámbito", async () => {
    await renderFicha({ search: "?enfoque=SAP&tecnologia=ORACLE,SAP&ccaa=Madrid" });
    expect(peticionesPerfil()[0].get("tecnologia")).toBe("SAP");
    expect(peticionesPerfil()[0].get("ccaa")).toBe("Madrid");
    expect(screen.getByText(/en Competencia, dentro de los filtros de tu ámbito\./)).toBeInTheDocument();
  });

  it("un periodo que ya no se ofrece abre todos los años", async () => {
    await renderFicha({ search: "?periodo=1999" });
    expect(peticionesPerfil()[0].has("fecha_desde")).toBe(false);
    expect(periodo()).toHaveTextContent("Todos los años");
  });

  it("el grupo viaja en los dos alcances, y el listado pide lo mismo que el perfil", async () => {
    await renderFicha({ search: "?ccaa=Madrid", groupIds: [8] });
    expect(peticionesPerfil()[0].get("empresa_ids")).toBe("7,8");

    await elegirPeriodo(TODO_SU_HISTORICO);
    expect((await segundaPeticion()).get("empresa_ids")).toBe("7,8");
    await waitFor(() => expect(screen.getByTestId("adjudicaciones")).toHaveTextContent(/^empresa_ids=7%2C8$/));
  });

  it("sin actividad en el ámbito ofrece saltar al histórico", async () => {
    await renderFicha({ search: "?ccaa=Madrid", contratos: 0 });
    expect(await screen.findByText("Sin adjudicaciones dentro de este ámbito")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Ver todo el histórico" }));
    expect((await segundaPeticion()).has("ccaa")).toBe(false);
    // En el histórico el vacío ya no es «de este ámbito»: no hay ámbito.
    expect(await screen.findByText("Sin adjudicaciones propias")).toBeInTheDocument();
  });

  it.each([
    ["Identidad", "identidad con 7,8"],
    ["Contra mí", "contra mí de 7 con 7,8"],
  ])("la pestaña «%s» recibe todas las identidades del grupo, como el perfil", async (name, recibido) => {
    await renderFicha({ groupIds: [8] });
    fireEvent.click(screen.getByRole("tab", { name }));
    expect(await screen.findByText(recibido)).toBeInTheDocument();
  });
});

it("una provincia del mapa abre lo que le compra, y de ahí se filtra la lista de contratos", async () => {
  await renderFicha();
  const mapa = within(await screen.findByRole("group", { name: /^Quién le compra/ }));
  fireEvent.click(mapa.getByRole("button", { name: /^Aena: 9 contratos/ }));

  const tarjeta = within(screen.getByRole("complementary", { name: "Sus cifras" }));
  expect(tarjeta.getByRole("heading", { level: 3, name: "Aena" })).toBeInTheDocument();
  fireEvent.click(tarjeta.getByRole("button", { name: "Ver los 9 contratos" }));
  expect(screen.getByTestId("adjudicaciones")).toHaveAttribute("data-organo", "Aena");

  fireEvent.click(tarjeta.getByRole("button", { name: "Volver a sus cifras" }));
  await waitFor(() => expect(tarjeta.getByRole("heading", { level: 3 })).toHaveFocus());
});

it("sin ratón, cualquier organismo se elige en la lista, también los que en el mapa no llevan nombre", async () => {
  await renderFicha();
  const organismo = screen.getByRole("combobox", { name: "Organismo" });
  expect(organismo).toHaveTextContent("Todos los organismos");
  // El perfil no los trae todos: se dice cuántos faltan.
  expect(await screen.findByText(/Salen los 2 que más, de 5\./)).toBeInTheDocument();
  fireEvent.click(organismo);
  fireEvent.click(await screen.findByRole("option", { name: /^Renfe, 120\smil/ }));
  const tarjeta = within(screen.getByRole("complementary", { name: "Sus cifras" }));
  expect(tarjeta.getByRole("heading", { level: 3, name: "Renfe" })).toBeInTheDocument();

  fireEvent.click(organismo);
  fireEvent.click(await screen.findByRole("option", { name: "Todos los organismos" }));
  expect(tarjeta.queryByRole("heading", { level: 3, name: "Renfe" })).not.toBeInTheDocument();
});

it("si el perfil no carga lo dice y deja volver", async () => {
  fetchWithAuth.mockRejectedValue(new Error("caído"));
  render(<CompanyProfile empresaId={7} />, { wrapper: conAmbito("") });
  expect(await screen.findByText("No se pudo abrir el perfil")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /Volver a competidores/ })).toHaveAttribute(
    "href",
    "/competencia?vista=competidores",
  );
});
