/**
 * Activación de la cuenta del alta cerrada con el enlace del correo
 * (`/verificar-correo#token=…`). El token sale de la URL al leerlo y no se
 * canjea solo: viaja con la contraseña que elige quien abrió el enlace. Cada
 * fallo explica qué hacer sin perder el token si no se gastó.
 *
 * La navegación dura se comprueba con la prop `irA`: jsdom no navega.
 */
import { StrictMode, type ReactElement } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";

vi.mock("@/lib/analytics", () => ({ registrarEvento: vi.fn(), primeraVez: vi.fn() }));

import VerificarCorreoPage from "@/app/verificar-correo/page";
import { VerificacionCorreo } from "@/app/verificar-correo/_components/verificacion-correo";
import { registrarEvento } from "@/lib/analytics";
import { conProveedores } from "@/test/proveedores";
import { apiResponde, cuerpoEnviado, respuesta } from "@/test/respuesta-api";

const TOKEN = "t".repeat(43);
const ELEGIDA = "Elegida-2026-Segura";
const USUARIO = { user_id: 7, email: "persona@example.test", display_name: null, is_admin: false, mfa_required: false };

const enLaUrl = (fragmento = "") => window.history.replaceState({}, "", `/verificar-correo${fragmento}`);
const pintar = (ui: ReactElement = <VerificarCorreoPage />) => render(ui, { wrapper: conProveedores() });

/** Rellena los dos campos y envía el formulario. */
async function elegir(contrasena = ELEGIDA, confirmacion = contrasena) {
  fireEvent.change(await screen.findByLabelText("Contraseña"), { target: { value: contrasena } });
  fireEvent.change(screen.getByLabelText("Confirmar contraseña"), { target: { value: confirmacion } });
  fireEvent.click(screen.getByRole("button", { name: "Activar mi cuenta" }));
}

beforeEach(() => enLaUrl(`#token=${TOKEN}`));

afterEach(() => {
  vi.unstubAllGlobals();
  vi.mocked(registrarEvento).mockClear();
});

it("al abrir el enlace saca el token de la URL y, sin canjearlo, pide la contraseña y explica por qué", async () => {
  // Canjearlo solo activaría la cuenta con la contraseña del alta, que pudo
  // escribir un tercero con el correo de otra persona.
  const fetchMock = apiResponde(200, USUARIO);
  pintar();

  expect(screen.getByRole("heading", { level: 1, name: "Activa tu cuenta" })).toBeInTheDocument();
  const campo = await screen.findByLabelText("Contraseña");
  expect(campo).toHaveAttribute("autocomplete", "new-password");
  expect(campo).toBeRequired();
  expect(screen.getByText(/puede ser la misma que escribiste al darte de alta/)).toBeInTheDocument();

  await waitFor(() => expect(window.location.hash).toBe(""));
  expect(window.location.pathname).toBe("/verificar-correo");
  expect(fetchMock).not.toHaveBeenCalled();
});

it("con 200 manda token y contraseña una sola vez, aun en StrictMode, y entra en /resumen", async () => {
  const fetchMock = apiResponde(200, USUARIO);
  const irA = vi.fn();
  pintar(
    <StrictMode>
      <VerificacionCorreo irA={irA} />
    </StrictMode>,
  );
  await elegir();

  await waitFor(() => expect(irA).toHaveBeenCalledWith("/resumen"));
  expect(fetchMock).toHaveBeenCalledExactlyOnceWith(
    "/api/v1/auth/verify-email",
    expect.objectContaining({ method: "POST" }),
  );
  expect(cuerpoEnviado(fetchMock)).toEqual({ token: TOKEN, password: ELEGIDA });
  expect(registrarEvento).toHaveBeenCalledWith("sesion_iniciada", { metodo: "registro" });
  expect(screen.getByRole("status")).toHaveTextContent("Cuenta activada");
});

it("dos contraseñas distintas no llegan a la API y devuelven el foco al campo", async () => {
  const fetchMock = apiResponde(200, USUARIO);
  pintar();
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
  const fetchMock = apiResponde(200, USUARIO);
  fetchMock.mockResolvedValueOnce(respuesta(422, { detail: motivo }));
  const irA = vi.fn();
  pintar(<VerificacionCorreo irA={irA} />);

  await elegir("Qwerty-Qwerty-2026");
  expect(await screen.findByRole("alert")).toHaveTextContent(motivo);
  expect(screen.getByLabelText("Contraseña")).toHaveFocus();

  await elegir();
  await waitFor(() => expect(irA).toHaveBeenCalledWith("/resumen"));
  expect(cuerpoEnviado(fetchMock, 1)).toEqual({ token: TOKEN, password: ELEGIDA });
});

it.each([
  ["la cuota de intentos", async () => respuesta(429, { detail: "Demasiados intentos." }), "Demasiados"],
  ["la red", () => Promise.reject(new TypeError("Failed to fetch")), "Sin conexión"],
])("un fallo de %s no gasta el enlace: se reenvía sin volver a escribir nada", async (_caso, fallo, texto) => {
  const fetchMock = apiResponde(200, USUARIO);
  fetchMock.mockImplementationOnce(fallo);
  const irA = vi.fn();
  pintar(<VerificacionCorreo irA={irA} />);

  await elegir();
  expect(await screen.findByRole("alert")).toHaveTextContent(texto);
  fireEvent.click(screen.getByRole("button", { name: "Activar mi cuenta" }));

  await waitFor(() => expect(irA).toHaveBeenCalledWith("/resumen"));
  expect(fetchMock).toHaveBeenCalledTimes(2);
  expect(cuerpoEnviado(fetchMock, 1)).toEqual({ token: TOKEN, password: ELEGIDA });
});

it("un enlace caducado o ya usado lo explica y ofrece pedir otro", async () => {
  apiResponde(400, { detail: "El enlace no es válido o ha caducado." });
  pintar();
  await elegir();

  expect(await screen.findByRole("alert")).toHaveTextContent("El enlace no es válido o ha caducado");
  expect(screen.getByRole("link", { name: "Pedir otro enlace" })).toHaveAttribute("href", "/login?modo=registro");
  expect(screen.getByRole("link", { name: "Iniciar sesión" })).toHaveAttribute("href", "/login");
  expect(registrarEvento).not.toHaveBeenCalled();
});

it("si se retiró el acceso lo dice y enlaza a pedirlo", async () => {
  apiResponde(403, { detail: "access_not_granted" });
  pintar();
  await elegir();

  const aviso = await screen.findByRole("alert");
  expect(aviso).toHaveTextContent("Este correo ya no tiene acceso a TenderFlow");
  expect(aviso).not.toHaveTextContent("access_not_granted");
  expect(screen.getByRole("link", { name: "Solicita acceso" })).toHaveAttribute("href", "/#solicitar-acceso");
  expect(screen.getByRole("link", { name: "Volver a iniciar sesión" })).toHaveAttribute("href", "/login");
});

it("sin token no llama a la API y explica qué hacer; pegar el enlace en la misma pestaña abre el formulario", async () => {
  enLaUrl();
  const fetchMock = apiResponde(200, USUARIO);
  pintar();

  expect(await screen.findByText("Falta el código del enlace")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Pedir otro enlace" })).toHaveAttribute("href", "/login?modo=registro");
  expect(screen.queryByLabelText("Contraseña")).toBeNull();
  expect(fetchMock).not.toHaveBeenCalled();

  enLaUrl(`#token=${TOKEN}`);
  act(() => void window.dispatchEvent(new HashChangeEvent("hashchange")));

  expect(await screen.findByLabelText("Contraseña")).toBeInTheDocument();
  expect(screen.queryByText("Falta el código del enlace")).toBeNull();
  await waitFor(() => expect(window.location.hash).toBe(""));
});
