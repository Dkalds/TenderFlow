/** Equipo › Organización: salir, traspasar y borrar (CU-26). Cada rol ve solo lo que puede hacer. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { callMethod, callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";
import { conProveedores } from "@/test/proveedores";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("@/lib/auth", () => ({
  useSession: () => ({ user: { user_id: 1, email: "dora@example.com" }, isLoading: false }),
}));

import { type Organization, useOrganizationStore } from "@/hooks/use-organization";
import { CicloOrganizacion } from "../ciclo-organizacion";

const API = "/api/v1/organizations/7";
const ACME: Organization = {
  id: 7,
  name: "Acme Consultores",
  role: "owner",
  is_personal: false,
  created_at: "2026-01-01",
};
const MIEMBROS = [
  { user_id: 1, role: "owner", status: "active", display_name: "Dora", email: "dora@example.com" },
  { user_id: 2, role: "admin", status: "active", display_name: "Sara", email: "sara@example.com" },
  { user_id: 3, role: "member", status: "revoked", display_name: "Rita", email: "rita@example.com" },
];

let respuestas: Record<string, [cuerpo: unknown, estado?: number]>;
const fetchMock = vi.fn(async (...call: unknown[]) => {
  const [cuerpo, estado] = respuestas[`${callMethod(call)} ${callUrl(call)}`] ?? [{}, 404];
  return jsonResponse(cuerpo, estado);
});

/** El cuerpo del `POST` a esa ruta, cuando llega a salir. */
async function enviado(ruta: string): Promise<unknown> {
  const buscar = () => fetchMock.mock.calls.find((c) => callMethod(c) === "POST" && callUrl(c) === `${API}${ruta}`);
  await waitFor(() => expect(buscar()).toBeDefined());
  const cuerpo = (buscar()![1] as RequestInit).body;
  return cuerpo ? JSON.parse(String(cuerpo)) : undefined;
}

const activa = () => useOrganizationStore.getState().activeOrganizationId;
const renderCiclo = (cambios: Partial<Organization> = {}) =>
  render(<CicloOrganizacion organizacion={{ ...ACME, ...cambios }} />, { wrapper: conProveedores() });

/** Pulsa el botón que abre el diálogo y devuelve las consultas dentro de él. */
async function abrirDialogo(boton: string | RegExp) {
  fireEvent.click(screen.getByRole("button", { name: boton }));
  return within(await screen.findByRole("dialog"));
}

beforeEach(() => {
  useOrganizationStore.setState({ activeOrganizationId: 7 });
  respuestas = {
    [`GET ${API}/members`]: [MIEMBROS],
    [`GET ${API}/deletion-preview`]: [{ oportunidades: 14, comentarios: 37, miembros: 2, adjuntos: -1, documentos: 1 }],
    [`POST ${API}/leave`]: [{ status: "ok" }],
    [`POST ${API}/transfer-ownership`]: [{ status: "ok" }],
    [`POST ${API}/delete`]: [{ oportunidades: 14, comentarios: 37, miembros: 2, adjuntos: 0 }],
  };
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

describe("Ciclo de la organización: lo que ve cada rol", () => {
  it("la organización personal no ofrece nada: ni se sale, ni se traspasa, ni se borra", () => {
    const { container } = renderCiclo({ is_personal: true });
    expect(container).toBeEmptyDOMElement();
  });

  it("un miembro solo puede salir", () => {
    renderCiclo({ role: "member" });
    expect(screen.getByRole("button", { name: /Salir de Acme Consultores/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Traspasar|Borrar/ })).not.toBeInTheDocument();
  });

  it("la propietaria no ve «salir»: se le dice qué hacer antes", () => {
    renderCiclo();
    expect(screen.queryByRole("button", { name: /Salir de/ })).not.toBeInTheDocument();
    expect(screen.getByText(/traspasa la propiedad antes de salir/)).toBeInTheDocument();
  });
});

describe("Salir", () => {
  it("pide confirmación, sale y deja de tener esa organización activa", async () => {
    renderCiclo({ role: "member" });
    const dialogo = await abrirDialogo(/Salir de Acme Consultores/);
    fireEvent.click(dialogo.getByRole("button", { name: "Salir" }));

    await enviado("/leave");
    await waitFor(() => expect(activa()).toBeNull());
  });

  it("si la API se niega, enseña su motivo en el diálogo", async () => {
    respuestas[`POST ${API}/leave`] = [{ detail: "Eres el propietario: traspasa la propiedad antes de salir." }, 409];
    renderCiclo({ role: "admin" });
    const dialogo = await abrirDialogo(/Salir de Acme Consultores/);
    fireEvent.click(dialogo.getByRole("button", { name: "Salir" }));

    expect(await dialogo.findByText(/Eres el propietario/)).toBeInTheDocument();
    expect(activa()).toBe(7);
  });
});

it("Traspasar solo ofrece miembros activos que no son quien mira, y confirma antes", async () => {
  renderCiclo();
  const selector = await screen.findByLabelText("Nuevo propietario");
  const opciones = within(selector).getAllByRole("option");
  expect(opciones.map((o) => o.textContent)).toEqual(["Elige a alguien", "Sara · sara@example.com"]);

  fireEvent.change(selector, { target: { value: "2" } });
  const dialogo = await abrirDialogo("Traspasar…");
  expect(dialogo.getByText(/quedarás como administrador/)).toBeInTheDocument();
  fireEvent.click(dialogo.getByRole("button", { name: "Traspasar la propiedad" }));

  expect(await enviado("/transfer-ownership")).toEqual({ nuevo_owner_user_id: 2 });
});

describe("Borrar", () => {
  it("enseña lo que se lleva, y solo borra tras teclear el nombre", async () => {
    renderCiclo();
    const dialogo = await abrirDialogo("Borrar la organización…");

    expect(await dialogo.findByText("14 oportunidades")).toBeInTheDocument();
    expect(dialogo.getByText("37 comentarios")).toBeInTheDocument();
    expect(dialogo.getByText("1 documento de la biblioteca")).toBeInTheDocument();
    // Un -1 es «no se pudo contar», nunca cero.
    expect(dialogo.getByText(/adjuntos: no se pudieron contar/)).toBeInTheDocument();

    const borrar = dialogo.getByRole("button", { name: "Borrar definitivamente" });
    expect(borrar).toBeDisabled();
    fireEvent.change(dialogo.getByLabelText(/para confirmar/), { target: { value: "Acme" } });
    expect(borrar).toBeDisabled();
    fireEvent.change(dialogo.getByLabelText(/para confirmar/), { target: { value: "Acme Consultores" } });
    fireEvent.click(borrar);

    // La API pide su palabra fija; el nombre es la confirmación de la persona.
    expect(await enviado("/delete")).toEqual({ confirmacion: "BORRAR" });
    await waitFor(() => expect(activa()).toBeNull());
  });

  it("con la sesión antigua ofrece volver a entrar", async () => {
    const type = "https://licitaciones-sap/errors/reauthentication-required";
    respuestas[`POST ${API}/delete`] = [{ type, detail: "Reauthenticate" }, 403];
    renderCiclo();
    const dialogo = await abrirDialogo("Borrar la organización…");
    fireEvent.change(dialogo.getByLabelText(/para confirmar/), { target: { value: "Acme Consultores" } });
    fireEvent.click(dialogo.getByRole("button", { name: "Borrar definitivamente" }));

    expect(await dialogo.findByRole("button", { name: "Volver a entrar" })).toBeInTheDocument();
    expect(activa()).toBe(7);
  });
});
