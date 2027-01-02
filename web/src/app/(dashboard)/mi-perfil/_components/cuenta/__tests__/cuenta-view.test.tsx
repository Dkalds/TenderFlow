/**
 * Mi perfil › Mi cuenta (CU-19): quién eres, la primera contraseña de quien solo
 * entra con un proveedor, y las sesiones.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { respuestaDeContrato } from "@/test/contrato";
import { conProveedores } from "@/test/proveedores";
import { apiDoble } from "@/test/respuesta-api";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
const sesion = vi.hoisted(() => ({ mfa_required: false }));
vi.mock("@/lib/auth", () => ({
  useSession: () => ({ user: { email: "ana@example.test", ...sesion }, isLoading: false, refresh: vi.fn() }),
}));

import CuentaView from "../cuenta-view";

const CUENTA = respuestaDeContrato("/api/v1/me/account");
const SESIONES = respuestaDeContrato("/api/v1/me/sessions");
const MIS_DATOS = "PATCH /api/v1/me/account";
let api: ReturnType<typeof apiDoble>;

const montar = () => render(<CuentaView />, { wrapper: conProveedores() });

beforeEach(() => {
  sesion.mfa_required = false;
  api = apiDoble({
    "GET /api/v1/me/account": [200, CUENTA],
    "GET /api/v1/me/sessions": [200, SESIONES],
    "GET /api/v1/me/mcp-clients": [200, { items: [], connect: null }],
    "GET /api/v1/me/keys": [200, { items: [] }],
    "DELETE /api/v1/me/sessions": [200, { sessions_revoked: 1 }],
    "DELETE /api/v1/me/sessions/sesion-portatil-viejo": [200, { status: "ok" }],
    "POST /api/v1/auth/password/first": [200, { detail: "ok" }],
    [MIS_DATOS]: [200, { ...CUENTA, display_name: "Ana Ruiz", cargo: "Preventa" }],
  });
});

describe("quién eres", () => {
  it("dice tu nombre, tu correo y con qué entras", async () => {
    montar();
    expect(await screen.findByLabelText("Nombre")).toHaveValue("Ana");
    expect(screen.getByText("ana@example.test")).toBeInTheDocument();
    expect(screen.getByText("Google").closest("li")).toHaveTextContent("Conectado");
    expect(screen.getByText("Segundo paso").closest("li")).toHaveTextContent("Sin activar");
  });

  it("guarda nombre y cargo, y no deja guardar lo que no ha cambiado ni un nombre vacío", async () => {
    montar();
    const nombre = await screen.findByLabelText("Nombre");
    const guardar = screen.getByRole("button", { name: "Guardar" });
    expect(guardar).toBeDisabled();

    fireEvent.change(nombre, { target: { value: "   " } });
    fireEvent.click(guardar);
    await waitFor(() => expect(nombre).toHaveAttribute("aria-invalid", "true"));
    expect(api.llamadas(MIS_DATOS)).toHaveLength(0);

    fireEvent.change(nombre, { target: { value: "Ana Ruiz" } });
    fireEvent.change(screen.getByLabelText("Cargo"), { target: { value: "Preventa" } });
    // Así te ve tu equipo, antes de guardarlo.
    expect(screen.getByText("Ana Ruiz").parentElement).toHaveTextContent("Preventa");
    fireEvent.click(guardar);
    await waitFor(() => expect(api.llamadas(MIS_DATOS)).toHaveLength(1));
    expect(api.llamadas(MIS_DATOS)[0].cuerpo).toEqual({ display_name: "Ana Ruiz", cargo: "Preventa" });
    await waitFor(() => expect(guardar).toBeDisabled());
  });

  it("si no carga lo dice, y lo demás sigue ahí", async () => {
    api.respuestas["GET /api/v1/me/account"] = [500, {}];
    montar();
    expect(await screen.findByText("No se pudo cargar tu cuenta")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Sesiones abiertas" })).toBeInTheDocument();
  });
});

describe("la contraseña", () => {
  it("sin ella no pide la actual: ofrece el enlace para crearla", async () => {
    api.respuestas["GET /api/v1/me/account"] = [200, { ...CUENTA, has_password: false }];
    montar();
    fireEvent.click(await screen.findByRole("button", { name: "Crear una contraseña" }));
    fireEvent.click(screen.getByRole("button", { name: "Enviarme el enlace" }));
    expect(await screen.findByText(/Te hemos enviado el enlace a ana@example\.test/)).toBeInTheDocument();
    expect(screen.queryByLabelText("Contraseña actual")).not.toBeInTheDocument();
  });

  it("con ella, se cambia escribiendo la actual", async () => {
    montar();
    fireEvent.click(await screen.findByRole("button", { name: "Cambiar la contraseña" }));
    expect(screen.getByLabelText("Contraseña actual")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Enviarme el enlace" })).not.toBeInTheDocument();
  });
});

describe("las sesiones", () => {
  it("la tuya no se puede cerrar aquí; las demás, una a una o de una vez", async () => {
    montar();
    const actual = (await screen.findByText("Esta sesión")).closest("li")!;
    expect(within(actual).queryByRole("button")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Cerrar la sesión de Safari en macOS" })).toBeInTheDocument();
  });

  it.each([
    ["Cerrar las demás", "/api/v1/me/sessions"],
    ["Cerrar la sesión de Safari en macOS", "/api/v1/me/sessions/sesion-portatil-viejo"],
  ])("«%s» la quita y vuelve a pedir la lista", async (name, ruta) => {
    montar();
    fireEvent.click(await screen.findByRole("button", { name }));
    await waitFor(() => expect(api.llamadas(`DELETE ${ruta}`)).toHaveLength(1));
    await waitFor(() => expect(api.llamadas("GET /api/v1/me/sessions").length).toBeGreaterThan(1));
  });

  it("con muchas enseña cinco, la tuya primero, y las demás a petición", async () => {
    const { items = [] } = SESIONES;
    const [otra] = items.filter((una) => !una.actual);
    api.respuestas["GET /api/v1/me/sessions"] = [
      200,
      {
        items: [
          ...Array.from({ length: 7 }, (_, i) => ({ ...otra, id: `otra-${i}` })),
          ...items.filter((una) => una.actual),
        ],
      },
    ];
    montar();
    const lista = (await screen.findByText("Esta sesión")).closest("ul")!;
    expect(within(lista).getAllByRole("listitem")).toHaveLength(5);
    expect(within(lista).getAllByRole("listitem")[0]).toHaveTextContent("Esta sesión");

    fireEvent.click(screen.getByRole("button", { name: "Ver las demás (3)" }));
    expect(within(lista).getAllByRole("listitem")).toHaveLength(8);
  });

  it("de una caducada dice que aún recibe los avisos, y deja cerrarla", async () => {
    const items = SESIONES.items?.map((una) => ({
      ...una,
      expires_at: una.actual ? "2999-01-01T00:00:00+00:00" : "2026-01-01T00:00:00+00:00",
    }));
    api.respuestas["GET /api/v1/me/sessions"] = [200, { items }];
    montar();
    const boton = await screen.findByRole("button", { name: "Cerrar la sesión de Safari en macOS" });
    expect(boton.closest("li")).toHaveTextContent("Caducada, pero aún recibe tus avisos");
    expect(screen.getByText("Esta sesión").closest("li")).not.toHaveTextContent("Caducada");
  });

  it("si solo está la tuya no ofrece cerrar otras", async () => {
    api.respuestas["GET /api/v1/me/sessions"] = [200, { items: SESIONES.items?.filter((una) => una.actual) }];
    montar();
    expect(await screen.findByText("Esta sesión")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Cerrar las demás" })).not.toBeInTheDocument();
  });
});

describe("lo que falta, arriba", () => {
  it("sin el segundo paso lo dice, nombra la sesión olvidada y deja activarlo ahí mismo", async () => {
    api.respuestas["POST /api/v1/auth/totp/setup"] = [
      200,
      { otpauth_uri: "otpauth://totp/Outvey:ana?secret=JBSWY3DPEHPK3PXP&issuer=Outvey" },
    ];
    montar();
    const frase = await screen.findByRole("heading", { name: /Falta el segundo paso/ });
    await waitFor(() => expect(frase).toHaveTextContent("Y hay una sesión olvidada."));
    fireEvent.click(screen.getByRole("button", { name: "Activarlo" }));
    expect(await screen.findByText("JBSW Y3DP EHPK 3PXP")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Activarlo" })).not.toBeInTheDocument();
  });

  it("con él y sin sesiones olvidadas, no pide nada", async () => {
    sesion.mfa_required = true;
    api.respuestas["GET /api/v1/me/sessions"] = [200, { items: SESIONES.items?.filter((una) => una.actual) }];
    montar();
    expect(await screen.findByRole("heading", { name: /Todo en orden/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Activarlo" })).not.toBeInTheDocument();
  });
});
