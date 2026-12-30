import { useEffect, type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";

import PasswordResetPage from "@/app/restablecer-contrasena/page";
import { conProveedores } from "@/test/proveedores";
import { apiResponde, cuerpoEnviado } from "@/test/respuesta-api";

const RUTA = "/restablecer-contrasena";
const TOKEN = "x".repeat(43);
const ELEGIDA = "NuevaClave-2026-Segura";

const enLaUrl = (fragmento = "", estado: object = {}) => window.history.replaceState(estado, "", `${RUTA}${fragmento}`);
const cambiarFragmento = (fragmento: string) => {
  enLaUrl(fragmento);
  act(() => void window.dispatchEvent(new HashChangeEvent("hashchange")));
};
const pintar = () => render(<PasswordResetPage />, { wrapper: conProveedores() });

beforeEach(() => enLaUrl());
afterEach(() => vi.unstubAllGlobals());

/** Pide el enlace y espera la confirmación, que es la misma exista o no la cuenta. */
async function pedirEnlace() {
  fireEvent.change(screen.getByLabelText("Correo electrónico"), { target: { value: "persona@example.test" } });
  fireEvent.click(screen.getByRole("button", { name: "Enviar enlace de recuperación" }));
  expect(await screen.findByText(/te llegará un enlace/)).toBeInTheDocument();
}

async function cambiarContrasena(confirmacion = ELEGIDA) {
  fireEvent.change(await screen.findByLabelText("Nueva contraseña"), { target: { value: ELEGIDA } });
  fireEvent.change(screen.getByLabelText("Confirmar contraseña"), { target: { value: confirmacion } });
  fireEvent.click(screen.getByRole("button", { name: "Actualizar contraseña" }));
}

describe("pedir el enlace", () => {
  it("confirma sin decir si la cuenta existe, y ofrece volver al login antes y una sola vez después", async () => {
    apiResponde(202, { detail: "ok" });
    pintar();

    expect(screen.getByRole("heading", { level: 1, name: "Restablecer contraseña" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Volver a iniciar sesión" })).toHaveAttribute("href", "/login");

    await pedirEnlace();
    expect(screen.getAllByRole("link", { name: "Volver a iniciar sesión" })).toHaveLength(1);
  });

  it("pegar el enlace en la pestaña donde se pidió muestra el formulario de confirmación", async () => {
    // Solo cambia el fragmento, así que la página no se recarga.
    apiResponde(202, { detail: "ok" });
    pintar();
    await pedirEnlace();

    cambiarFragmento(`#token=${TOKEN}`);

    expect(await screen.findByLabelText("Nueva contraseña")).toBeInTheDocument();
    expect(screen.queryByText(/te llegará un enlace/)).toBeNull();
    expect(screen.getByRole("button", { name: "Actualizar contraseña" })).toBeInTheDocument();
    expect(window.location.hash).toBe("");
  });
});

describe("con el token del enlace", () => {
  beforeEach(() => enLaUrl(`#token=${TOKEN}`));

  it("la contraseña nueva se puede mostrar, y la confirmación con ella", async () => {
    pintar();

    const nueva = await screen.findByLabelText("Nueva contraseña");
    expect(nueva).toHaveAttribute("type", "password");
    fireEvent.click(screen.getByRole("button", { name: "Mostrar contraseña" }));
    expect(nueva).toHaveAttribute("type", "text");
    expect(screen.getByLabelText("Confirmar contraseña")).toHaveAttribute("type", "text");
    // La pista de la política va enlazada al campo, no suelta debajo.
    expect(nueva.getAttribute("aria-describedby")).toContain("new-password-ayuda");
  });

  it("rechaza dos contraseñas distintas sin enviar el token", async () => {
    const fetchMock = apiResponde(200, { status: "ok" });
    pintar();
    await cambiarContrasena("Distinta-2026-Segura");

    expect(await screen.findByRole("alert")).toHaveTextContent("no coinciden");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("saca el token de la URL al montar, lo envía al confirmar y ofrece volver al login", async () => {
    const fetchMock = apiResponde(200, { status: "ok" });
    pintar();

    await screen.findByLabelText("Nueva contraseña");
    expect(window.location.hash).toBe("");
    expect(window.location.pathname).toBe(RUTA);

    await cambiarContrasena();

    expect(await screen.findByText(/Contraseña actualizada/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Volver a iniciar sesión" })).toHaveAttribute("href", "/login");
    expect(fetchMock.mock.calls[0][0]).toBe("/api/v1/auth/password-reset/confirm");
    expect(cuerpoEnviado(fetchMock)).toEqual({ token: TOKEN, password: ELEGIDA });
  });

  it("un cambio de fragmento sin token no borra el que ya se leyó", async () => {
    pintar();
    await screen.findByLabelText("Nueva contraseña");

    cambiarFragmento("#otra-cosa");

    expect(screen.getByLabelText("Nueva contraseña")).toBeInTheDocument();
  });

  it("un error de la API al confirmar se anuncia y queda enlazado a los campos", async () => {
    apiResponde(400, { detail: "El enlace no es válido o ha caducado." });
    pintar();
    await cambiarContrasena();

    const aviso = await screen.findByRole("alert");
    expect(aviso).toHaveTextContent("El enlace no es válido o ha caducado.");
    const nueva = screen.getByLabelText("Nueva contraseña");
    expect(nueva).toHaveAttribute("aria-invalid", "true");
    expect(nueva.getAttribute("aria-describedby")).toContain("reset-error");
    expect(document.getElementById("reset-error")).toContainElement(aviso);
    expect(screen.queryByText(/Contraseña actualizada/)).toBeNull();
  });

  it("quita el fragmento de modo que el router de Next se entere y no lo reponga", async () => {
    // Next guarda su propia copia de la URL y la reescribe en la barra (un
    // `router.refresh()`, por ejemplo). Solo se entera de un `replaceState`
    // ajeno si pasa por su parche —que instala en un efecto posterior al de la
    // página— y si el estado no lleva su marca `__NA`.
    enLaUrl(`#token=${TOKEN}`, { __NA: true });
    const vistoPorNext: string[] = [];

    function RouterDeNext({ children }: { children: ReactNode }) {
      useEffect(() => {
        const original = window.history.replaceState.bind(window.history);
        window.history.replaceState = (estado, sinUso, url) => {
          const propio = (estado as { __NA?: boolean } | null)?.__NA === true;
          if (!propio && url) vistoPorNext.push(String(url));
          original(estado, sinUso, url);
        };
        return () => {
          window.history.replaceState = original;
        };
      }, []);
      return <>{children}</>;
    }

    render(
      <RouterDeNext>
        <PasswordResetPage />
      </RouterDeNext>,
      { wrapper: conProveedores() },
    );

    await waitFor(() => expect(vistoPorNext).toEqual([RUTA]));
    expect(window.location.hash).toBe("");
  });
});
