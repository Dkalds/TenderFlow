/** Las hojas de Empresa que no son de capacidad: quién las abre, qué se lee y qué se guarda (CU-30). */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { Organization } from "@/hooks/use-organization";
import politicaApi from "@/test/fixtures/pursuit-adjuntos-politica.json";
import { respuestaDeContrato } from "@/test/contrato";
import { conProveedores } from "@/test/proveedores";
import { cuerpos, pedidas, respuesta, servir } from "@/test/respuesta-api";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("@/lib/auth", () => ({ useSession: () => ({ user: null }) }));
vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

import { irA } from "@/test/navegacion-superficial";
import { EmpresaView } from "../empresa-view";

const API = "/api/v1/organizations/7";
const ACME: Organization = { id: 7, name: "Acme", role: "owner", is_personal: false, created_at: "2026-01-01" };
const AJUSTES = {
  ...respuestaDeContrato("/api/v1/organizations/{organization_id}/settings"),
  tecnologias: ["SAP"],
  ccaas: ["Madrid"],
  importe_min: 40_000,
  tecnologias_disponibles: ["SAP", "ORACLE"],
};

let api: Record<string, unknown>;
let fetchMock: ReturnType<typeof servir>;

function pintar(ancla: string, cambios: Partial<Organization> = {}) {
  irA(`/equipo?tab=organizacion#${ancla}`);
  const vista = (organizacion: Organization) => (
    <EmpresaView
      organizacion={organizacion}
      canManage={organizacion.role === "owner" || organizacion.role === "admin"}
      onPersonas={vi.fn()}
    />
  );
  const { rerender } = render(vista({ ...ACME, ...cambios }), { wrapper: conProveedores() });
  return { con: (otros: Partial<Organization>) => rerender(vista({ ...ACME, ...otros })) };
}
/** El diálogo de «cambios sin guardar» llega con el primer cambio. */
const DESCARGA = { timeout: 15_000 };
const hoja = async (name: string) => within(await screen.findByRole("dialog", { name }));

beforeEach(() => {
  api = {
    [`GET ${API}/settings`]: AJUSTES,
    [`PUT ${API}/settings`]: AJUSTES,
    "GET /api/v1/meta/filters": { ...respuestaDeContrato("/api/v1/meta/filters"), ccaa: ["Madrid", "Aragón"] },
  };
  // Lo de debajo de la hoja, que aquí no se mira.
  fetchMock = servir((url, metodo) => api[`${metodo} ${url.split("?")[0]}`] ?? respuesta(404, { detail: "sin dato" }));
});
afterEach(() => irA("/equipo"));

describe("qué concursos miras", () => {
  const TITULO = "Qué concursos miras";

  it("guarda las tecnologías, las comunidades y el importe mínimo", async () => {
    pintar("tecnologias");
    const ambito = await hoja(TITULO);
    fireEvent.click(await ambito.findByRole("checkbox", { name: /Oracle/i }));
    fireEvent.change(ambito.getByLabelText("Desde qué importe (€)"), { target: { value: "100000" } });
    fireEvent.click(ambito.getByRole("button", { name: "Dónde: 1 seleccionada" }));
    fireEvent.click(await screen.findByRole("option", { name: /Aragón/ }));
    fireEvent.click(ambito.getByRole("button", { name: /^Guardar/ }));

    await waitFor(() =>
      expect(cuerpos(fetchMock, "PUT")).toEqual([
        { tecnologias: ["SAP", "ORACLE"], ccaas: ["Madrid", "Aragón"], importe_min: 100_000 },
      ]),
    );
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("lo que acota sin tener campo aquí, como los CPV al importar una empresa, se ve y se puede quitar", async () => {
    api[`GET ${API}/settings`] = { ...AJUSTES, cpvs: ["72"], importe_max: 200_000 };
    pintar("tecnologias");
    const ambito = await hoja(TITULO);
    expect(await ambito.findByText(/CPV 72 · hasta 200\smil\s€\./)).toBeInTheDocument();
    fireEvent.click(ambito.getByRole("button", { name: "Quitarlo" }));
    expect(ambito.getByRole("status")).toHaveTextContent("Se quita al guardar.");
    fireEvent.click(ambito.getByRole("button", { name: /^Guardar/ }));

    await waitFor(() =>
      expect(cuerpos(fetchMock, "PUT")).toEqual([
        {
          tecnologias: ["SAP"],
          ccaas: ["Madrid"],
          importe_min: 40_000,
          cpvs: [],
          importe_max: null,
          tipos_organo: [],
          procedimientos_excluidos: [],
        },
      ]),
    );
  });

  it("un importe que no se entiende no se guarda como si no hubiera mínimo", async () => {
    pintar("tecnologias");
    const ambito = await hoja(TITULO);
    const importe = await ambito.findByLabelText("Desde qué importe (€)");
    fireEvent.change(importe, { target: { value: "cien mil" } });
    fireEvent.click(ambito.getByRole("button", { name: /^Guardar/ }));
    expect(importe).toHaveFocus();
    expect(cuerpos(fetchMock, "PUT")).toEqual([]);
  });

  it("quien no administra lo lee, sin poder cambiarlo", async () => {
    pintar("tecnologias", { role: "member" });
    const ambito = await hoja(TITULO);
    const sap = await ambito.findByRole("checkbox", { name: "SAP" });
    expect(sap).toBeChecked();
    expect(sap).toBeDisabled();
    expect(ambito.queryByRole("button", { name: /^Guardar/ })).not.toBeInTheDocument();
  });

  it("cerrarla con cambios a medias pregunta antes de perderlos", async () => {
    pintar("tecnologias");
    const oracle = await (await hoja(TITULO)).findByRole("checkbox", { name: /Oracle/i });
    fireEvent.click(oracle);
    fireEvent.keyDown(oracle, { key: "Escape" });

    fireEvent.click(await screen.findByRole("button", { name: "Seguir editando" }, DESCARGA));
    expect(await (await hoja(TITULO)).findByRole("checkbox", { name: /Oracle/i })).toBeChecked();

    fireEvent.keyDown(oracle, { key: "Escape" });
    fireEvent.click(await screen.findByRole("button", { name: "Salir sin guardar" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(cuerpos(fetchMock, "PUT")).toEqual([]);
  });

  it("la biblioteca también, con un documento a medio subir", async () => {
    api["GET /api/v1/pursuits/adjuntos/politica"] = { ...politicaApi, almacen_disponible: true };
    api[`GET ${API}/documentos`] = [];
    pintar("biblioteca");
    const biblioteca = await hoja("Biblioteca de documentos");
    fireEvent.click(await biblioteca.findByRole("button", { name: "Subir documento" }));
    const titulo = biblioteca.getByLabelText("Título");
    fireEvent.change(titulo, { target: { value: "ISO 27001" } });
    fireEvent.keyDown(titulo, { key: "Escape" });

    fireEvent.click(await screen.findByRole("button", { name: "Seguir editando" }, DESCARGA));
    expect(titulo).toHaveValue("ISO 27001");
  });

  it("lo que se deja a medias en una organización no aparece en otra", async () => {
    api["GET /api/v1/organizations/8/settings"] = { ...AJUSTES, organization_id: 8 };
    const { con } = pintar("tecnologias");
    fireEvent.click(await (await hoja(TITULO)).findByRole("checkbox", { name: /Oracle/i }));
    con({ id: 8, name: "Otra" });
    await waitFor(() => expect(pedidas(fetchMock, "/organizations/8/settings")).not.toHaveLength(0));
    expect(await (await hoja(TITULO)).findByRole("checkbox", { name: /Oracle/i })).not.toBeChecked();
  });
});

describe("los NIF", () => {
  const TITULO = "Los NIF de tu empresa";

  it("si no se pueden leer lo dice, en vez de invitar a declararlos otra vez", async () => {
    api[`GET ${API}/nifs`] = respuesta(500, { detail: "caída" });
    pintar("nif");
    const nifs = await hoja(TITULO);
    expect(await nifs.findByText("No se pudo cargar la identidad fiscal")).toBeInTheDocument();
    expect(nifs.queryByText(/Todavía no hay ningún NIF/)).not.toBeInTheDocument();
    expect(nifs.queryByRole("textbox")).not.toBeInTheDocument();
  });

  it("quien no administra no los pide ni los ve", async () => {
    pintar("nif", { role: "viewer" });
    expect(await (await hoja(TITULO)).findByText(/^Solo el propietario o un administrador/)).toBeInTheDocument();
    expect(pedidas(fetchMock, "/nifs")).toEqual([]);
  });
});

describe("en el espacio personal", () => {
  it.each([
    ["Abrir tu biblioteca", "Biblioteca de documentos"],
    ["Elegir tus tecnologías", "Qué concursos miras"],
  ])("«%s» abre su hoja", async (enlace, titulo) => {
    pintar("", { is_personal: true });
    fireEvent.click(await screen.findByRole("button", { name: enlace }));
    await hoja(titulo);
  });

  it("un enlace a los datos de la empresa lleva a crearla, no a una hoja que no tiene", async () => {
    pintar("nif", { is_personal: true });
    expect(await screen.findByRole("heading", { name: /^¿Cuál es el NIF de tu empresa\?/ })).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});
