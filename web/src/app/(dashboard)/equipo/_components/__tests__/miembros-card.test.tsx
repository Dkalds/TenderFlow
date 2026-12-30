/**
 * La tabla del equipo: quién puede cambiar qué, y qué sale hacia la API.
 *
 * Al propietario no se le puede cambiar el rol ni revocar, y quien no gestiona
 * no ve ningún control. Es la interfaz de un permiso que el backend también
 * comprueba: aquí se fija que no se ofrezca lo que va a rechazar.
 */
import { QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { callMethod, callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";
import type { Organization, OrganizationMember } from "@/hooks/use-organization";
import { crearQueryClientDePrueba } from "@/test/query-client";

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

/** API doblada: el listado (o su fallo) y el `PUT` de un miembro. */
function stubApi({ miembros = MIEMBROS, estadoGet = 200, estadoPut = 200 } = {}) {
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) =>
    callMethod([input, init]) === "PUT"
      ? jsonResponse(estadoPut === 200 ? MIEMBROS[1] : { detail: "no" }, estadoPut)
      : jsonResponse(estadoGet === 200 ? miembros : { detail: "caída" }, estadoGet),
  );
  vi.stubGlobal("fetch", fn);
  return fn;
}

function pintar({ canManage = true, organizacion = EQUIPO } = {}) {
  const onSelectOrganization = vi.fn();
  render(
    <QueryClientProvider client={crearQueryClientDePrueba()}>
      <MiembrosCard
        organizations={[organizacion, { ...EQUIPO, id: 22, name: "Otra", role: "viewer" }]}
        activeOrganization={organizacion}
        activeOrganizationId={organizacion.id}
        onSelectOrganization={onSelectOrganization}
        canManage={canManage}
      />
    </QueryClientProvider>,
  );
  return { onSelectOrganization };
}

const fila = async (texto: string) => within((await screen.findByText(texto)).closest("tr")!);
/** Lo diferido y lo que espera a la API no está al primer render: hay que darle tiempo a salir. */
const noAparece = (buscar: () => Promise<unknown>) => expect(buscar()).rejects.toThrow();
const puts = (fn: ReturnType<typeof stubApi>) =>
  fn.mock.calls
    .filter((llamada) => callMethod(llamada) === "PUT")
    .map((llamada) => ({ url: callUrl(llamada), cuerpo: JSON.parse(String(llamada[1]?.body)) as unknown }));

afterEach(() => {
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

describe("MiembrosCard — permisos", () => {
  it("quien gestiona cambia a los demás, pero no al propietario", async () => {
    stubApi();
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
    stubApi();
    pintar();
    expect((await fila("Usuario 3")).getByText("Revocado")).toBeInTheDocument();
    expect((await fila("Bruno")).queryByText("Activo")).toBeNull();
  });

  it("quien no gestiona lee la tabla sin ningún control", async () => {
    stubApi();
    pintar({ canManage: false });
    const otro = await fila("Bruno");
    expect(otro.getByText("Miembro")).toBeInTheDocument();
    expect(otro.queryByRole("combobox")).toBeNull();
    expect(otro.queryByRole("button")).toBeNull();
    await noAparece(() => screen.findByText("alta de miembros", {}, { timeout: 200 }));
  });
});

describe("MiembrosCard — cambios", () => {
  it("cambiar el rol conserva el estado", async () => {
    const fetch = stubApi();
    pintar();
    fireEvent.keyDown((await fila("Bruno")).getByRole("combobox"), { key: "Enter" });
    fireEvent.click(await screen.findByRole("option", { name: "Administrador" }));

    await waitFor(() => expect(puts(fetch)).toHaveLength(1));
    expect(puts(fetch)[0]).toEqual({
      url: "/api/v1/organizations/21/members/2",
      cuerpo: { user_id: 2, role: "admin", status: "active" },
    });
  });

  it("revocar y reactivar conservan el rol, y lo confirman", async () => {
    const fetch = stubApi();
    pintar();
    fireEvent.click((await fila("Bruno")).getByRole("button", { name: "Revocar" }));
    await waitFor(() => expect(toastSuccess).toHaveBeenCalledWith("Miembro revocado"));
    // Sin nombre ni correo se le nombra por su id.
    fireEvent.click((await fila("Usuario 3")).getByRole("button", { name: "Reactivar" }));
    await waitFor(() => expect(toastSuccess).toHaveBeenCalledWith("Miembro reactivado"));

    expect(puts(fetch).map((p) => p.cuerpo)).toEqual([
      { user_id: 2, role: "member", status: "revoked" },
      { user_id: 3, role: "member", status: "active" },
    ]);
  });

  it("si la API lo rechaza avisa una vez y no lo da por hecho", async () => {
    stubApi({ estadoPut: 403 });
    pintar();
    fireEvent.click((await fila("Bruno")).getByRole("button", { name: "Revocar" }));
    await waitFor(() => expect(toastError).toHaveBeenCalledOnce());
    expect(toastSuccess).not.toHaveBeenCalled();
  });
});

describe("MiembrosCard — sin saber qué organización es", () => {
  const pintarSinActiva = (estado: "cargando" | "error" | "listo") =>
    render(
      <QueryClientProvider client={crearQueryClientDePrueba()}>
        <MiembrosCard
          organizations={[]}
          estadoOrganizaciones={estado}
          activeOrganization={undefined}
          activeOrganizationId={undefined}
          onSelectOrganization={vi.fn()}
          canManage={false}
        />
      </QueryClientProvider>,
    );

  it("mientras carga no dice que no haya miembros", () => {
    stubApi();
    pintarSinActiva("cargando");
    expect(screen.getByRole("combobox", { name: "Organización activa" })).toHaveTextContent("Cargando…");
    expect(screen.queryByText(/Todavía no hay miembros/)).toBeNull();
    expect(screen.queryByText(/Elige una organización/)).toBeNull();
  });

  it("si el listado falla lo dice y deja reintentar", () => {
    stubApi();
    pintarSinActiva("error");
    expect(screen.getByRole("alert")).toHaveTextContent("No se pudo cargar tu organización");
    expect(screen.getByRole("button", { name: /Reintentar/ })).toBeInTheDocument();
    expect(screen.queryByText(/Todavía no hay miembros/)).toBeNull();
  });

  it("con el listado y sin ninguna elegida, pide elegir", () => {
    stubApi();
    pintarSinActiva("listo");
    expect(screen.getByText("Elige una organización para ver su equipo")).toBeInTheDocument();
    expect(screen.queryByText(/Todavía no hay miembros/)).toBeNull();
  });
});

describe("MiembrosCard — estados", () => {
  it("un fallo al cargar no se lee como «no hay miembros», y se puede reintentar", async () => {
    const fetch = stubApi({ estadoGet: 500 });
    pintar();
    expect(await screen.findByText("No se pudieron cargar los miembros")).toBeInTheDocument();
    expect(screen.queryByText(/Todavía no hay miembros/)).toBeNull();

    const antes = fetch.mock.calls.length;
    fireEvent.click(screen.getByRole("button", { name: /Reintentar/ }));
    await waitFor(() => expect(fetch.mock.calls.length).toBeGreaterThan(antes));
  });

  it.each([
    [true, "Añade el primero con su correo."],
    [false, "Quien administre la organización puede añadir miembros."],
  ])("vacía, orienta según si puede gestionar (%s)", async (canManage, pista) => {
    stubApi({ miembros: [] });
    pintar({ canManage });
    expect(await screen.findByText(pista)).toBeInTheDocument();
  });

  it("la organización personal explica que no admite miembros", async () => {
    stubApi();
    pintar({ organizacion: { ...EQUIPO, is_personal: true } });
    expect(screen.getByRole("note")).toHaveTextContent("no admite más miembros");
    await noAparece(() => screen.findByRole("table", {}, { timeout: 200 }));
  });

  it("el selector cambia de organización por su id", async () => {
    stubApi();
    const { onSelectOrganization } = pintar();
    fireEvent.keyDown(screen.getByRole("combobox", { name: "Organización activa" }), { key: "Enter" });
    fireEvent.click(await screen.findByRole("option", { name: "Otra · Solo lectura" }));
    expect(onSelectOrganization).toHaveBeenCalledWith(22);
  });
});
