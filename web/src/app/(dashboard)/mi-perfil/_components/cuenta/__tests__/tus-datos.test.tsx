/** Mi perfil › Mi cuenta: llevarte tus datos y eliminar la cuenta (CU-17). */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { onlineManager } from "@tanstack/react-query";
import { conProveedores } from "@/test/proveedores";
import { crearQueryClientDePrueba } from "@/test/query-client";
import { apiDoble, REAUTENTICACION } from "@/test/respuesta-api";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
const session = { user: null as { email: string } | null, isLoading: false };
vi.mock("@/lib/auth", () => ({ useSession: () => session }));

import { TusDatos } from "../tus-datos";

const BORRAR = "DELETE /api/v1/me";
const irA = vi.fn();
// Otra consulta viva de la pantalla, como la campana.
const campana = vi.fn(() => Promise.resolve(1));

function montar() {
  const cliente = crearQueryClientDePrueba();
  render(<TusDatos />, { wrapper: conProveedores(cliente) });
  return () => cliente.fetchQuery({ queryKey: ["campana"], queryFn: campana });
}
const abrir = () => fireEvent.click(screen.getByRole("button", { name: "Eliminar la cuenta" }));
const boton = () => screen.queryByRole("button", { name: /Eliminar mi cuenta definitivamente/ });
const confirmar = (value: string) => fireEvent.change(screen.getByLabelText(/para confirmar/), { target: { value } });

/** Elimina la cuenta con esa respuesta de la API. */
function eliminar(...respuesta: [status: number, cuerpo?: unknown]) {
  const { llamadas } = apiDoble({ [BORRAR]: respuesta });
  const consultar = montar();
  abrir();
  confirmar("ana@example.test");
  fireEvent.click(boton()!);
  return { llamadas, consultar };
}

beforeEach(() => {
  session.user = { email: "ana@example.test" };
  vi.stubGlobal("location", {
    pathname: "/mi-perfil",
    set href(destino: string) {
      irA(destino);
    },
  });
});
afterEach(() => onlineManager.setOnline(true));

describe("Tus datos", () => {
  it("ofrece la descarga, y el borrado no aparece hasta pedirlo", () => {
    montar();
    expect(screen.getByRole("button", { name: "Descargar mis datos" })).toBeEnabled();
    expect(screen.getByText(/No se puede deshacer/)).toBeInTheDocument();
    expect(boton()).not.toBeInTheDocument();
  });

  it("dice qué se borra y qué queda, y no deja borrar hasta escribir el email exacto", () => {
    montar();
    abrir();
    expect(screen.getByText(/las copias que añadiste a tus oportunidades/)).toBeInTheDocument();
    expect(screen.getByText(/Los demás adjuntos de tus oportunidades no se borran/)).toBeInTheDocument();

    expect(boton()).toBeDisabled();
    confirmar("otra@example.test");
    expect(boton()).toBeDisabled();
    confirmar("ana@example.test");
    expect(boton()).toBeEnabled();
  });

  it("no ofrece el borrado si no hay sesión con email", () => {
    session.user = null;
    montar();
    expect(screen.queryByRole("button", { name: "Eliminar la cuenta" })).not.toBeInTheDocument();
  });

  it.each<[string, [number, unknown], RegExp]>([
    ["ofrece volver a entrar si la sesión es antigua", REAUTENTICACION, /Vuelve a entrar para eliminar tu cuenta/],
    [
      "nombra la organización que se quedaría sin dueño",
      [409, { detail: "Eres la única persona propietaria de «Norte». Traspasa la propiedad antes." }],
      /Eres la única persona propietaria de «Norte»/,
    ],
  ])("el borrado rechazado %s, y la pantalla vuelve a consultar", async (_caso, respuesta, esperado) => {
    const { consultar } = eliminar(...respuesta);
    expect(await screen.findByText(esperado)).toBeInTheDocument();
    await consultar();
    expect(campana).toHaveBeenCalled();
  });

  it("si quedan documentos sin borrar lo dice y no se va a /login hasta que la persona quiera", async () => {
    const message = "Quedan documentos de tu biblioteca personal sin borrar (2).";
    const { consultar } = eliminar(200, { status: "ok", message, documentos_sin_borrar: 2 });

    expect(await screen.findByText(message)).toBeInTheDocument();
    expect(boton()).not.toBeInTheDocument();
    // La sesión ya no existe: una consulta de fondo daría 401 y la sacaría de aquí.
    void consultar();
    await Promise.resolve();
    expect(campana).not.toHaveBeenCalled();
    expect(irA).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Salir" }));
    expect(irA).toHaveBeenCalledWith("/login");
  });

  it("el borrado viaja con CSRF y con la confirmación que exige la API, y si se borró todo va a /login", async () => {
    document.cookie = "csrf_token=tok-123";
    const { llamadas } = eliminar(200, { status: "ok", message: "Listo.", documentos_sin_borrar: 0 });
    await waitFor(() => expect(irA).toHaveBeenCalledWith("/login"));
    const [{ url, cuerpo, cabeceras }] = llamadas(BORRAR);
    expect(url).toBe("/api/v1/me");
    expect(cabeceras?.["X-CSRF-Token"]).toBe("tok-123");
    expect(cuerpo).toEqual({ confirmation: "DELETE" });
  });
});
