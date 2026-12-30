/**
 * El alcance del dossier: qué manda la ficha al servidor con «Tu ámbito» y con
 * «Todo el histórico», y que el modo viaja en la URL. Lo que va debajo son
 * dobles: aquí importa lo que se pide, no cómo se pinta.
 */
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { withNuqsTestingAdapter } from "nuqs/adapters/testing";
import { conProveedores } from "@/test/proveedores";

const { fetchWithAuth } = vi.hoisted(() => ({ fetchWithAuth: vi.fn() }));
vi.mock("@/lib/api-client", () => ({ fetchWithAuth }));
vi.mock("@/lib/analytics", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/analytics")>()),
  registrarEvento: vi.fn(),
}));
vi.mock("@/hooks/use-seguimiento", () => ({
  useSeguimiento: () => ({ ids: new Set<string>(), sigue: () => false, isLoading: false, enVuelo: false }),
}));
vi.mock("@/components/competitors/company-profile-summary", () => ({ CompanyProfileSummary: () => null }));
vi.mock("@/components/competitors/company-awards", () => ({
  CompanyAwards: ({ scopeQuery }: { scopeQuery: string }) => <p data-testid="adjudicaciones">{scopeQuery}</p>,
}));
// «Identidad» y «Contra mí» se cargan con `next/dynamic`, y las dos tienen su propio test.
vi.mock("next/dynamic", () => ({
  default:
    () =>
    ({ empresaIds, empresaKey }: { empresaIds?: number[]; empresaKey?: string }) => (
      <p>{`${empresaKey ? `contra mí de ${empresaKey}` : "identidad"} con ${empresaIds?.join(",")}`}</p>
    ),
}));

import { CompanyProfile } from "../company-profile";

async function renderFicha({
  search = "",
  groupIds,
  contratos = 4,
}: { search?: string; groupIds?: number[]; contratos?: number } = {}) {
  // Sólo los campos que lee la ficha fuera del resumen y del listado.
  const perfil = {
    empresa: { empresa_id: 7, nombre: "Ejemplo Digital", es_ute: false },
    actividad_historica: { contratos: 8, importe_total: 900_000 },
    totales: { contratos, organos: 2 },
    participaciones_ute: [],
  };
  fetchWithAuth.mockImplementation(async (url: string) => (url.includes("/perfil") ? perfil : {}));
  const onUrlUpdate = vi.fn();
  const Nuqs = withNuqsTestingAdapter({ searchParams: search, onUrlUpdate });
  render(
    <Nuqs>
      <CompanyProfile empresaId={7} groupIds={groupIds} />
    </Nuqs>,
    { wrapper: conProveedores() },
  );
  await screen.findByRole("heading", { name: "Ejemplo Digital" });
  return { onUrlUpdate };
}

/** Parámetros de cada petición del perfil, en el orden en que salieron. */
function peticionesPerfil(): URLSearchParams[] {
  return fetchWithAuth.mock.calls
    .map(([url]) => new URL(url as string, "http://x"))
    .filter((url) => url.pathname.includes("/perfil"))
    .map((url) => url.searchParams);
}

/** Pulsa el botón que cambia de alcance y devuelve lo que vuelve a pedir. */
async function pasarAlHistorico(name = "Todo el histórico") {
  fireEvent.click(screen.getByRole("button", { name }));
  await waitFor(() => expect(peticionesPerfil()).toHaveLength(2));
  return peticionesPerfil()[1];
}

describe("CompanyProfile · alcance", () => {
  it("por defecto aplica el ámbito de la barra y deja elegir periodo", async () => {
    await renderFicha({ search: "?ccaa=Madrid&tecnologia=SAP" });

    const [primera] = peticionesPerfil();
    expect(primera.get("ccaa")).toBe("Madrid");
    expect(primera.get("tecnologia")).toBe("SAP");
    // El título de la ruta solo lleva el número: la ficha pone el nombre.
    expect(document.title).toBe("Ejemplo Digital | TenderFlow");
    expect(screen.getByRole("button", { name: "Tu ámbito" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("group", { name: "Periodo" })).toBeInTheDocument();
  });

  it("«Todo el histórico» pide la actividad entera, lo dice y lo deja en la URL", async () => {
    const { onUrlUpdate } = await renderFicha({ search: "?ccaa=Madrid&tecnologia=SAP&fecha_desde=2025-01-01" });
    // Con fechas en la barra, «Tu ámbito» arranca en «Filtro global».
    expect(peticionesPerfil()[0].get("fecha_desde")).toBe("2025-01-01");

    const historico = await pasarAlHistorico();
    for (const clave of ["ccaa", "tecnologia", "importe_min", "fecha_desde", "fecha_hasta"]) {
      expect(historico.has(clave)).toBe(false);
    }
    // La barra sigue enseñando sus filtros: la ficha tiene que decir que no los usa.
    expect(screen.getByText(/sin los filtros del ámbito ni fechas/)).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Periodo" })).not.toBeInTheDocument();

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
    expect(screen.getByRole("button", { name: "Todo el histórico" })).toHaveAttribute("aria-pressed", "true");
  });

  it("el grupo viaja en los dos alcances, y el listado pide lo mismo que el perfil", async () => {
    await renderFicha({ search: "?ccaa=Madrid", groupIds: [8] });
    expect(peticionesPerfil()[0].get("empresa_ids")).toBe("7,8");

    expect((await pasarAlHistorico()).get("empresa_ids")).toBe("7,8");
    const listado = new URLSearchParams(screen.getByTestId("adjudicaciones").textContent ?? "");
    expect(listado.get("empresa_ids")).toBe("7,8");
    expect(listado.has("ccaa")).toBe(false);
  });

  it("sin actividad en el ámbito ofrece saltar al histórico", async () => {
    await renderFicha({ search: "?ccaa=Madrid", contratos: 0 });
    expect(await screen.findByText("Sin adjudicaciones dentro de este ámbito")).toBeInTheDocument();

    expect((await pasarAlHistorico("Ver todo el histórico")).has("ccaa")).toBe(false);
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
