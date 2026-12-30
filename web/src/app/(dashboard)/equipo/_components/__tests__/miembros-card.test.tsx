/** La tabla del equipo: no ofrece lo que el backend va a rechazar, y qué sale hacia la API. */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { Organization, OrganizationMember } from "@/hooks/use-organization";
import { conProveedores } from "@/test/proveedores";
import { cuerpos, escrituras, respuesta, servir } from "@/test/respuesta-api";

const { toastSuccess, toastError } = vi.hoisted(() => ({ toastSuccess: vi.fn(), toastError: vi.fn() }));
vi.mock("@/lib/toast", () => ({ toast: { success: toastSuccess, error: toastError } }));
vi.mock("../anadir-miembro-form", () => ({ AnadirMiembroForm: () => <p>alta de miembros</p> }));

import { MiembrosCard } from "../miembros-card";

const EQUIPO: Organization = { id: 21, name: "Equipo SAP", role: "owner", is_personal: false, created_at: "" };

const miembro = (user_id: number, cambios: Partial<OrganizationMember>): OrganizationMember => ({
  user_id,
  organization_id: 21,
  role: "member",
  status: "active",
  created_at: "",
  updated_at: "",
  ...cambios,
});

const MIEMBROS = [
  miembro(1, { display_name: "Ada", email: "ada@ejemplo.es", role: "owner" }),
  miembro(2, { display_name: "Bruno", email: "bruno@ejemplo.es" }),
  miembro(3, { status: "revoked" }),
];

/** Pinta la tarjeta con la API doblada: el listado (o su fallo) y el `PUT` de un miembro. */
function pintar({
  canManage = true,
  organizacion = EQUIPO,
  miembros = MIEMBROS,
  estadoGet = 200,
  estadoPut = 200,
} = {}) {
  const fetchMock = servir((_url, metodo) =>
    metodo === "PUT"
      ? respuesta(estadoPut, estadoPut === 200 ? MIEMBROS[1] : { detail: "no" })
      : respuesta(estadoGet, estadoGet === 200 ? miembros : { detail: "caída" }),
  );
  const onSelectOrganization = vi.fn();
  render(
    <MiembrosCard
      organizations={[organizacion, { ...EQUIPO, id: 22, name: "Otra", role: "viewer" }]}
      activeOrganization={organizacion}
      activeOrganizationId={organizacion.id}
      onSelectOrganization={onSelectOrganization}
      canManage={canManage}
    />,
    { wrapper: conProveedores() },
  );
  return { fetchMock, onSelectOrganization };
}

const fila = async (texto: string) => within((await screen.findByText(texto)).closest("tr")!);
/** Lo diferido y lo que espera a la API no está al primer render: hay que darle tiempo a salir. */
const noAparece = (buscar: () => Promise<unknown>) => expect(buscar()).rejects.toThrow();

describe("MiembrosCard", () => {
  it("quien gestiona cambia a los demás, pero no al propietario", async () => {
    pintar();
    const propietario = await fila("Ada");
    expect(propietario.getByText("Propietario")).toBeInTheDocument();
    expect(propietario.queryByRole("combobox")).toBeNull();
    expect(propietario.queryByRole("button")).toBeNull();

    const otro = await fila("Bruno");
    expect(otro.getByRole("combobox", { name: "Rol de Bruno" })).toBeInTheDocument();
    expect(otro.getByRole("button", { name: "Revocar" })).toBeInTheDocument();
    expect(await screen.findByText("alta de miembros")).toBeInTheDocument();
  });

  it("solo escribe el estado que no es el normal", async () => {
    pintar();
    expect((await fila("Usuario 3")).getByText("Revocado")).toBeInTheDocument();
    expect((await fila("Bruno")).queryByText("Activo")).toBeNull();
  });

  it("quien no gestiona lee la tabla sin ningún control", async () => {
    pintar({ canManage: false });
    const otro = await fila("Bruno");
    expect(otro.getByText("Miembro")).toBeInTheDocument();
    expect(otro.queryByRole("combobox")).toBeNull();
    expect(otro.queryByRole("button")).toBeNull();
    await noAparece(() => screen.findByText("alta de miembros", {}, { timeout: 200 }));
  });

  it("cambiar el rol conserva el estado", async () => {
    const { fetchMock } = pintar();
    fireEvent.keyDown((await fila("Bruno")).getByRole("combobox"), { key: "Enter" });
    fireEvent.click(await screen.findByRole("option", { name: "Administrador" }));

    const cambio = { user_id: 2, role: "admin", status: "active" };
    await waitFor(() => expect(escrituras(fetchMock)).toEqual([["PUT", "/api/v1/organizations/21/members/2", cambio]]));
  });

  it("revocar y reactivar conservan el rol, y lo confirman", async () => {
    const { fetchMock } = pintar();
    fireEvent.click((await fila("Bruno")).getByRole("button", { name: "Revocar" }));
    await waitFor(() => expect(toastSuccess).toHaveBeenCalledWith("Miembro revocado"));
    // Sin nombre ni correo se le nombra por su id.
    fireEvent.click((await fila("Usuario 3")).getByRole("button", { name: "Reactivar" }));
    await waitFor(() => expect(toastSuccess).toHaveBeenCalledWith("Miembro reactivado"));

    expect(cuerpos(fetchMock, "PUT")).toEqual([
      { user_id: 2, role: "member", status: "revoked" },
      { user_id: 3, role: "member", status: "active" },
    ]);
  });

  it("si la API lo rechaza avisa una vez y no lo da por hecho", async () => {
    pintar({ estadoPut: 403 });
    fireEvent.click((await fila("Bruno")).getByRole("button", { name: "Revocar" }));
    await waitFor(() => expect(toastError).toHaveBeenCalledOnce());
    expect(toastSuccess).not.toHaveBeenCalled();
  });

  it("un fallo al cargar no se lee como «no hay miembros», y se puede reintentar", async () => {
    const { fetchMock } = pintar({ estadoGet: 500 });
    expect(await screen.findByText("No se pudieron cargar los miembros")).toBeInTheDocument();
    expect(screen.queryByText(/Todavía no hay miembros/)).toBeNull();

    const antes = fetchMock.mock.calls.length;
    fireEvent.click(screen.getByRole("button", { name: /Reintentar/ }));
    await waitFor(() => expect(fetchMock.mock.calls.length).toBeGreaterThan(antes));
  });

  it.each([
    [true, "Añade el primero con su correo."],
    [false, "Quien administre la organización puede añadir miembros."],
  ])("vacía, orienta según si puede gestionar (%s)", async (canManage, pista) => {
    pintar({ canManage, miembros: [] });
    expect(await screen.findByText(pista)).toBeInTheDocument();
  });

  it("la organización personal explica que no admite miembros", async () => {
    pintar({ organizacion: { ...EQUIPO, is_personal: true } });
    expect(screen.getByRole("note")).toHaveTextContent("no admite más miembros");
    await noAparece(() => screen.findByRole("table", {}, { timeout: 200 }));
  });

  it("el selector cambia de organización por su id", async () => {
    const { onSelectOrganization } = pintar();
    fireEvent.keyDown(screen.getByRole("combobox", { name: "Organización activa" }), { key: "Enter" });
    fireEvent.click(await screen.findByRole("option", { name: "Otra · Solo lectura" }));
    expect(onSelectOrganization).toHaveBeenCalledWith(22);
  });
});

describe("MiembrosCard sin saber qué organización es", () => {
  function pintarSinActiva(estado: "cargando" | "error" | "listo") {
    servir(() => respuesta(200, MIEMBROS));
    render(
      <MiembrosCard
        organizations={[]}
        estadoOrganizaciones={estado}
        activeOrganization={undefined}
        activeOrganizationId={undefined}
        onSelectOrganization={vi.fn()}
        canManage={false}
      />,
      { wrapper: conProveedores() },
    );
    // En ningún caso se lee como un equipo vacío.
    expect(screen.queryByText(/Todavía no hay miembros/)).toBeNull();
  }

  it("mientras carga lo dice, y no pide elegir", () => {
    pintarSinActiva("cargando");
    expect(screen.getByRole("combobox", { name: "Organización activa" })).toHaveTextContent("Cargando…");
    expect(screen.queryByText(/Elige una organización/)).toBeNull();
  });

  it("si el listado falla lo dice y deja reintentar", () => {
    pintarSinActiva("error");
    expect(screen.getByRole("alert")).toHaveTextContent("No se pudo cargar tu organización");
    expect(screen.getByRole("button", { name: /Reintentar/ })).toBeInTheDocument();
  });

  it("con el listado y sin ninguna elegida, pide elegir", () => {
    pintarSinActiva("listo");
    expect(screen.getByText("Elige una organización para ver su equipo")).toBeInTheDocument();
  });
});
