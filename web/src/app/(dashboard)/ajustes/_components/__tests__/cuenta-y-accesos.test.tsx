/**
 * Ajustes › Cuenta, y de Seguridad las sesiones, las aplicaciones conectadas y la
 * primera contraseña de quien solo entra con un proveedor (CU-19).
 */
import * as React from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { respuestaDeContrato } from "@/test/contrato";
import { conProveedores } from "@/test/proveedores";
import { apiDoble } from "@/test/respuesta-api";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("@/lib/auth", () => ({
  useSession: () => ({ user: { email: "ana@example.test", mfa_required: false }, isLoading: false, refresh: vi.fn() }),
}));

import CuentaView from "@/app/(dashboard)/ajustes/_components/cuenta-view";
import SeguridadView from "@/app/(dashboard)/ajustes/_components/seguridad-view";

const CUENTA = respuestaDeContrato("/api/v1/me/account");
const SESIONES = respuestaDeContrato("/api/v1/me/sessions");
const RENOMBRAR = "PATCH /api/v1/me/account";
let api: ReturnType<typeof apiDoble>;

const montar = (vista: React.ReactElement) => render(vista, { wrapper: conProveedores() });

beforeEach(() => {
  api = apiDoble({
    "GET /api/v1/me/account": [200, CUENTA],
    "GET /api/v1/me/sessions": [200, SESIONES],
    "GET /api/v1/me/mcp-clients": [200, respuestaDeContrato("/api/v1/me/mcp-clients")],
    "DELETE /api/v1/me/sessions": [200, { sessions_revoked: 1 }],
    "DELETE /api/v1/me/mcp-clients/cliente-claude": [200, { status: "ok" }],
    "POST /api/v1/auth/password/first": [200, { detail: "ok" }],
    [RENOMBRAR]: [200, { ...CUENTA, display_name: "Ana Ruiz" }],
  });
});

describe("Cuenta", () => {
  it("dice quién eres y con qué entras", async () => {
    montar(<CuentaView />);
    expect(await screen.findByLabelText("Nombre")).toHaveValue("Ana");
    expect(screen.getByText("ana@example.test")).toBeInTheDocument();
    expect(screen.getByText("Google").closest("li")).toHaveTextContent("Vinculado");
    expect(screen.getByText("Verificación en dos pasos").closest("li")).toHaveTextContent("Desactivada");
  });

  it("cambia el nombre, y no deja guardar lo que no ha cambiado ni uno vacío", async () => {
    montar(<CuentaView />);
    const campo = await screen.findByLabelText("Nombre");
    const guardar = screen.getByRole("button", { name: "Guardar nombre" });
    expect(guardar).toBeDisabled();

    fireEvent.change(campo, { target: { value: "   " } });
    fireEvent.click(guardar);
    await waitFor(() => expect(campo).toHaveAttribute("aria-invalid", "true"));
    expect(api.llamadas(RENOMBRAR)).toHaveLength(0);

    fireEvent.change(campo, { target: { value: "Ana Ruiz" } });
    fireEvent.click(guardar);
    await waitFor(() => expect(api.llamadas(RENOMBRAR)).toHaveLength(1));
    expect(api.llamadas(RENOMBRAR)[0].cuerpo).toEqual({ display_name: "Ana Ruiz" });
    await waitFor(() => expect(guardar).toBeDisabled());
  });
});

describe("Seguridad: contraseña de quien entra con un proveedor", () => {
  it("sin contraseña no pide la actual: ofrece el enlace para crearla", async () => {
    api.respuestas["GET /api/v1/me/account"] = [200, { ...CUENTA, has_password: false }];
    montar(<SeguridadView />);
    fireEvent.click(await screen.findByRole("button", { name: "Enviarme el enlace" }));
    expect(await screen.findByText(/Te hemos enviado el enlace a ana@example\.test/)).toBeInTheDocument();
    expect(screen.queryByLabelText("Contraseña actual")).not.toBeInTheDocument();
  });

  it("con contraseña, el formulario de siempre", async () => {
    montar(<SeguridadView />);
    expect(await screen.findByLabelText("Contraseña actual")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Enviarme el enlace" })).not.toBeInTheDocument();
  });
});

describe("Seguridad: sesiones y aplicaciones conectadas", () => {
  it("la sesión actual no se puede cerrar; las demás, de una vez", async () => {
    montar(<SeguridadView />);
    const actual = (await screen.findByText("Esta sesión")).closest("li")!;
    expect(within(actual).queryByRole("button")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Cerrar la sesión de Safari en macOS" })).toBeInTheDocument();
  });

  it.each([
    ["Cerrar las demás", "/api/v1/me/sessions", "/api/v1/me/sessions"],
    ["Desconectar Claude", "/api/v1/me/mcp-clients/cliente-claude", "/api/v1/me/mcp-clients"],
  ])("«%s» la quita y vuelve a pedir la lista", async (name, ruta, lista) => {
    montar(<SeguridadView />);
    fireEvent.click(await screen.findByRole("button", { name }));
    await waitFor(() => expect(api.llamadas(`DELETE ${ruta}`)).toHaveLength(1));
    await waitFor(() => expect(api.llamadas(`GET ${lista}`).length).toBeGreaterThan(1));
  });

  it("con muchas enseña cinco, la tuya primero, y las demás a petición", async () => {
    const { items = [] } = SESIONES;
    const [otra] = items.filter((sesion) => !sesion.actual);
    api.respuestas["GET /api/v1/me/sessions"] = [
      200,
      {
        items: [
          ...Array.from({ length: 7 }, (_, i) => ({ ...otra, id: `otra-${i}` })),
          ...items.filter((sesion) => sesion.actual),
        ],
      },
    ];
    montar(<SeguridadView />);
    const lista = (await screen.findByText("Esta sesión")).closest("ul")!;
    expect(within(lista).getAllByRole("listitem")).toHaveLength(5);
    expect(within(lista).getAllByRole("listitem")[0]).toHaveTextContent("Esta sesión");

    fireEvent.click(screen.getByRole("button", { name: "Ver las demás (3)" }));
    expect(within(lista).getAllByRole("listitem")).toHaveLength(8);
  });

  it("si solo está tu sesión no ofrece cerrar otras, y sin aplicaciones explica qué aparecería", async () => {
    api.respuestas["GET /api/v1/me/sessions"] = [200, { items: SESIONES.items?.filter((sesion) => sesion.actual) }];
    api.respuestas["GET /api/v1/me/mcp-clients"] = [200, { items: [] }];
    montar(<SeguridadView />);
    expect(await screen.findByText("Esta sesión")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Cerrar las demás" })).not.toBeInTheDocument();
    expect(await screen.findByText("No has conectado ninguna aplicación")).toBeInTheDocument();
  });
});
