/**
 * Ajustes › Cuenta y lo que Seguridad añadió a la contraseña y al segundo
 * factor: las sesiones, las aplicaciones conectadas y la primera contraseña de
 * quien solo entra con un proveedor (CU-19).
 */
import * as React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClientProvider } from "@tanstack/react-query";
import { respuestaDeContrato } from "@/test/contrato";
import { crearQueryClientDePrueba } from "@/test/query-client";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("@/lib/auth", () => ({
  useSession: () => ({ user: { email: "ana@example.test", mfa_required: false }, isLoading: false, refresh: vi.fn() }),
}));

import CuentaView from "@/app/(dashboard)/ajustes/_components/cuenta-view";
import SeguridadView from "@/app/(dashboard)/ajustes/_components/seguridad-view";

const CUENTA = respuestaDeContrato("/api/v1/me/account");

let respuestas: Record<string, { status: number; body: unknown }>;
const fetchMock = vi.fn();

function peticion([entrada, init]: unknown[]) {
  const url = (entrada instanceof Request ? entrada.url : String(entrada)).replace(/^https?:\/\/[^/]+/, "");
  const metodo = entrada instanceof Request ? entrada.method : ((init as RequestInit | undefined)?.method ?? "GET");
  return `${metodo} ${url}`;
}

const llamadas = (clave: string) => fetchMock.mock.calls.filter((llamada) => peticion(llamada) === clave);

function renderVista(vista: React.ReactElement) {
  return render(<QueryClientProvider client={crearQueryClientDePrueba()}>{vista}</QueryClientProvider>);
}

beforeEach(() => {
  respuestas = {
    "GET /api/v1/me/account": { status: 200, body: CUENTA },
    "GET /api/v1/me/sessions": { status: 200, body: respuestaDeContrato("/api/v1/me/sessions") },
    "GET /api/v1/me/mcp-clients": { status: 200, body: respuestaDeContrato("/api/v1/me/mcp-clients") },
    "DELETE /api/v1/me/sessions": { status: 200, body: { sessions_revoked: 1 } },
    "DELETE /api/v1/me/mcp-clients/cliente-claude": { status: 200, body: { status: "ok" } },
    "POST /api/v1/auth/password/first": { status: 200, body: { detail: "ok" } },
    "PATCH /api/v1/me/account": { status: 200, body: { ...CUENTA, display_name: "Ana Ruiz" } },
  };
  fetchMock.mockImplementation((...args: unknown[]) => {
    const r = respuestas[peticion(args)] ?? { status: 404, body: {} };
    return Promise.resolve(
      new Response(JSON.stringify(r.body), { status: r.status, headers: { "Content-Type": "application/json" } }),
    );
  });
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

describe("Cuenta", () => {
  it("dice quién eres y con qué entras", async () => {
    renderVista(<CuentaView />);
    expect(await screen.findByLabelText("Nombre")).toHaveValue("Ana");
    expect(screen.getByText("ana@example.test")).toBeInTheDocument();
    expect(screen.getByText("Google").closest("li")).toHaveTextContent("Vinculado");
    expect(screen.getByText("Verificación en dos pasos").closest("li")).toHaveTextContent("Desactivada");
  });

  it("cambia el nombre, y no deja guardar lo que no ha cambiado ni uno vacío", async () => {
    renderVista(<CuentaView />);
    const campo = await screen.findByLabelText("Nombre");
    const guardar = screen.getByRole("button", { name: "Guardar nombre" });
    expect(guardar).toBeDisabled();

    fireEvent.change(campo, { target: { value: "   " } });
    fireEvent.click(guardar);
    await waitFor(() => expect(campo).toHaveAttribute("aria-invalid", "true"));
    expect(llamadas("PATCH /api/v1/me/account")).toHaveLength(0);

    fireEvent.change(campo, { target: { value: "Ana Ruiz" } });
    fireEvent.click(guardar);
    await waitFor(() => expect(llamadas("PATCH /api/v1/me/account")).toHaveLength(1));
    const [, init] = llamadas("PATCH /api/v1/me/account")[0];
    expect(JSON.parse(String((init as RequestInit).body))).toEqual({ display_name: "Ana Ruiz" });
    await waitFor(() => expect(guardar).toBeDisabled());
  });
});

describe("Seguridad: contraseña de quien entra con un proveedor", () => {
  it("sin contraseña no pide la actual: ofrece el enlace para crearla", async () => {
    respuestas["GET /api/v1/me/account"].body = { ...CUENTA, has_password: false };
    renderVista(<SeguridadView />);

    fireEvent.click(await screen.findByRole("button", { name: "Enviarme el enlace" }));
    expect(await screen.findByText(/Te hemos enviado el enlace a ana@example\.test/)).toBeInTheDocument();
    expect(screen.queryByLabelText("Contraseña actual")).not.toBeInTheDocument();
  });

  it("con contraseña, el formulario de siempre", async () => {
    renderVista(<SeguridadView />);
    expect(await screen.findByLabelText("Contraseña actual")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Enviarme el enlace" })).not.toBeInTheDocument();
  });
});

describe("Seguridad: sesiones", () => {
  it("marca la actual, que no se puede cerrar, y cierra las demás de una vez", async () => {
    renderVista(<SeguridadView />);
    const actual = (await screen.findByText("Esta sesión")).closest("li")!;
    expect(within(actual).queryByRole("button")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Cerrar la sesión de Safari en macOS" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Cerrar las demás" }));
    await waitFor(() => expect(llamadas("DELETE /api/v1/me/sessions")).toHaveLength(1));
    await waitFor(() => expect(llamadas("GET /api/v1/me/sessions").length).toBeGreaterThan(1));
  });

  it("con muchas enseña cinco, la tuya primero, y las demás a petición", async () => {
    const { items = [] } = respuestaDeContrato("/api/v1/me/sessions");
    const [otra] = items.filter((sesion) => !sesion.actual);
    respuestas["GET /api/v1/me/sessions"].body = {
      items: [...Array.from({ length: 7 }, (_, i) => ({ ...otra, id: `otra-${i}` })), ...items.filter((s) => s.actual)],
    };
    renderVista(<SeguridadView />);
    const lista = (await screen.findByText("Esta sesión")).closest("ul")!;
    expect(within(lista).getAllByRole("listitem")).toHaveLength(5);
    expect(within(lista).getAllByRole("listitem")[0]).toHaveTextContent("Esta sesión");

    fireEvent.click(screen.getByRole("button", { name: "Ver las demás (3)" }));
    expect(within(lista).getAllByRole("listitem")).toHaveLength(8);
  });

  it("si solo está la tuya no ofrece cerrar otras", async () => {
    const { items = [] } = respuestaDeContrato("/api/v1/me/sessions");
    respuestas["GET /api/v1/me/sessions"].body = { items: items.filter((sesion) => sesion.actual) };
    renderVista(<SeguridadView />);
    await screen.findByText("Esta sesión");
    expect(screen.queryByRole("button", { name: "Cerrar las demás" })).not.toBeInTheDocument();
  });
});

describe("Seguridad: aplicaciones conectadas", () => {
  it("desconecta una y vuelve a pedir la lista", async () => {
    renderVista(<SeguridadView />);
    fireEvent.click(await screen.findByRole("button", { name: "Desconectar Claude" }));
    await waitFor(() => expect(llamadas("DELETE /api/v1/me/mcp-clients/cliente-claude")).toHaveLength(1));
    await waitFor(() => expect(llamadas("GET /api/v1/me/mcp-clients").length).toBeGreaterThan(1));
  });

  it("sin ninguna, explica qué aparecería", async () => {
    respuestas["GET /api/v1/me/mcp-clients"].body = { items: [] };
    renderVista(<SeguridadView />);
    expect(await screen.findByText("No has conectado ninguna aplicación")).toBeInTheDocument();
  });
});
