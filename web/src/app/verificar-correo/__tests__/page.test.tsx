/**
 * Activación de la cuenta del alta cerrada con el enlace del correo
 * (`/verificar-correo#token=…`).
 *
 * Lo que se fija: el token sale de la URL al leerlo y **no se canjea solo**:
 * viaja con la contraseña que elige quien abrió el enlace. Con 200 se entra en
 * `/resumen`, y cada fallo explica qué hacer sin perder el token si no se gastó.
 *
 * La navegación dura se comprueba con la prop `irA` del componente: jsdom no
 * navega. El resto pasa por la página tal cual.
 */
import { StrictMode, type ReactElement } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render as renderRTL, screen, waitFor } from "@testing-library/react";
import { QueryClientProvider } from "@tanstack/react-query";
import { crearQueryClientDePrueba } from "@/test/query-client";

// El canje es una mutación: la pantalla se monta con el cliente que lleva el
// aviso global, así que un toast de más también se vería.
function render(ui: ReactElement) {
  const client = crearQueryClientDePrueba();
  return renderRTL(ui, {
    wrapper: ({ children }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>,
  });
}

vi.mock("@/lib/analytics", () => ({ registrarEvento: vi.fn(), primeraVez: vi.fn() }));

import VerificarCorreoPage from "@/app/verificar-correo/page";
import { VerificacionCorreo } from "@/app/verificar-correo/_components/verificacion-correo";
import { registrarEvento } from "@/lib/analytics";

const TOKEN = "t".repeat(43);
const ELEGIDA = "Elegida-2026-Segura";

function respuesta(status: number, cuerpo: unknown): Response {
  return new Response(JSON.stringify(cuerpo), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const USUARIO = { user_id: 7, email: "persona@example.test", display_name: null, is_admin: false, mfa_required: false };

/** Rellena los dos campos y envía el formulario. */
async function elegir(contrasena = ELEGIDA, confirmacion = contrasena) {
  fireEvent.change(await screen.findByLabelText("Contraseña"), { target: { value: contrasena } });
  fireEvent.change(screen.getByLabelText("Confirmar contraseña"), { target: { value: confirmacion } });
  fireEvent.click(screen.getByRole("button", { name: "Activar mi cuenta" }));
}

function cuerpoEnviado(fetchMock: ReturnType<typeof vi.fn>, llamada = 0): unknown {
  const [, init] = fetchMock.mock.calls[llamada] as [string, RequestInit];
  return JSON.parse(String(init.body));
}

beforeEach(() => {
  window.history.replaceState({}, "", `/verificar-correo#token=${TOKEN}`);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.mocked(registrarEvento).mockClear();
});

describe("VerificarCorreoPage", () => {
  it("no canjea el enlace al abrirlo: pide la contraseña y explica por qué", async () => {
    // Canjearlo solo activaba la cuenta con la contraseña del alta, que pudo
    // escribir un tercero con el correo de otra persona.
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    render(<VerificarCorreoPage />);

    const campo = await screen.findByLabelText("Contraseña");
    expect(campo).toHaveAttribute("autocomplete", "new-password");
    expect(campo).toBeRequired();
    expect(screen.getByText(/puede ser la misma que escribiste al darte de alta/)).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("con 200 manda token y contraseña una sola vez, aun en StrictMode, y entra en /resumen", async () => {
    const fetchMock = vi.fn().mockResolvedValue(respuesta(200, USUARIO));
    vi.stubGlobal("fetch", fetchMock);
    const irA = vi.fn();

    render(
      <StrictMode>
        <VerificacionCorreo irA={irA} />
      </StrictMode>,
    );
    await elegir();

    await waitFor(() => expect(irA).toHaveBeenCalledWith("/resumen"));
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/api/v1/auth/verify-email");
    expect(init.method).toBe("POST");
    expect(cuerpoEnviado(fetchMock)).toEqual({ token: TOKEN, password: ELEGIDA });
    expect(registrarEvento).toHaveBeenCalledWith("sesion_iniciada", { metodo: "registro" });
    expect(screen.getByRole("status")).toHaveTextContent("Cuenta activada");
  });

  it("saca el token de la URL en cuanto lo lee", async () => {
    render(<VerificarCorreoPage />);

    await waitFor(() => expect(window.location.hash).toBe(""));
    expect(window.location.pathname).toBe("/verificar-correo");
  });

  it("dos contraseñas distintas no llegan a la API y devuelven el foco al campo", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    render(<VerificarCorreoPage />);

    await elegir(ELEGIDA, "Distinta-2026-Segura");

    expect(await screen.findByRole("alert")).toHaveTextContent("no coinciden");
    const campo = screen.getByLabelText("Contraseña");
    expect(campo).toHaveFocus();
    expect(campo).toHaveAttribute("aria-invalid", "true");
    expect(campo.getAttribute("aria-describedby")).toContain("verificar-error");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("una contraseña rechazada por la API se corrige en el mismo formulario, con el mismo token", async () => {
    const motivo = "La contraseña contiene un patrón débil conocido";
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(respuesta(422, { detail: motivo }))
      .mockResolvedValueOnce(respuesta(200, USUARIO));
    vi.stubGlobal("fetch", fetchMock);
    const irA = vi.fn();
    render(<VerificacionCorreo irA={irA} />);

    await elegir("Qwerty-Qwerty-2026");
    expect(await screen.findByRole("alert")).toHaveTextContent(motivo);
    expect(screen.getByLabelText("Contraseña")).toHaveFocus();

    await elegir();
    await waitFor(() => expect(irA).toHaveBeenCalledWith("/resumen"));
    expect(cuerpoEnviado(fetchMock, 1)).toEqual({ token: TOKEN, password: ELEGIDA });
  });

  it("un enlace caducado o ya usado lo explica y ofrece pedir otro", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(respuesta(400, { detail: "El enlace no es válido o ha caducado." })),
    );
    render(<VerificarCorreoPage />);
    await elegir();

    const aviso = await screen.findByRole("alert");
    expect(aviso).toHaveTextContent("El enlace no es válido o ha caducado");
    expect(screen.getByRole("link", { name: "Pedir otro enlace" })).toHaveAttribute("href", "/login?modo=registro");
    expect(screen.getByRole("link", { name: "Iniciar sesión" })).toHaveAttribute("href", "/login");
    expect(registrarEvento).not.toHaveBeenCalled();
  });

  it("si se retiró el acceso lo dice y enlaza a pedirlo", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(respuesta(403, { detail: "access_not_granted" })));
    render(<VerificarCorreoPage />);
    await elegir();

    const aviso = await screen.findByRole("alert");
    expect(aviso).toHaveTextContent("Este correo ya no tiene acceso a TenderFlow");
    expect(aviso).not.toHaveTextContent("access_not_granted");
    expect(screen.getByRole("link", { name: "Solicita acceso" })).toHaveAttribute("href", "/#solicitar-acceso");
    expect(screen.getByRole("link", { name: "Volver a iniciar sesión" })).toHaveAttribute("href", "/login");
  });

  it("sin token no llama a la API y explica qué hacer", async () => {
    window.history.replaceState({}, "", "/verificar-correo");
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    render(<VerificarCorreoPage />);

    expect(await screen.findByText("Falta el código del enlace")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Pedir otro enlace" })).toHaveAttribute("href", "/login?modo=registro");
    expect(screen.queryByLabelText("Contraseña")).toBeNull();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it.each([
    ["la cuota de intentos", () => Promise.resolve(respuesta(429, { detail: "Demasiados intentos." })), "Demasiados"],
    ["la red", () => Promise.reject(new TypeError("Failed to fetch")), "Sin conexión"],
  ])("un fallo de %s no gasta el enlace: se reenvía con lo mismo", async (_caso, fallo, texto) => {
    const fetchMock = vi.fn().mockImplementationOnce(fallo).mockResolvedValueOnce(respuesta(200, USUARIO));
    vi.stubGlobal("fetch", fetchMock);
    const irA = vi.fn();
    render(<VerificacionCorreo irA={irA} />);

    await elegir();
    expect(await screen.findByRole("alert")).toHaveTextContent(texto);
    // Sin volver a escribir nada: los campos conservan lo que había.
    fireEvent.click(screen.getByRole("button", { name: "Activar mi cuenta" }));

    await waitFor(() => expect(irA).toHaveBeenCalledWith("/resumen"));
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(cuerpoEnviado(fetchMock, 1)).toEqual({ token: TOKEN, password: ELEGIDA });
  });

  it("pegar el enlace en la misma pestaña abre el formulario", async () => {
    window.history.replaceState({}, "", "/verificar-correo");
    render(<VerificarCorreoPage />);
    await screen.findByText("Falta el código del enlace");

    window.history.replaceState({}, "", `/verificar-correo#token=${TOKEN}`);
    act(() => {
      window.dispatchEvent(new HashChangeEvent("hashchange"));
    });

    expect(await screen.findByLabelText("Contraseña")).toBeInTheDocument();
    expect(screen.queryByText("Falta el código del enlace")).toBeNull();
    await waitFor(() => expect(window.location.hash).toBe(""));
  });

  it("tiene un titular de página", async () => {
    render(<VerificarCorreoPage />);

    expect(screen.getByRole("heading", { level: 1, name: "Activa tu cuenta" })).toBeInTheDocument();
    await screen.findByLabelText("Contraseña");
  });
});
