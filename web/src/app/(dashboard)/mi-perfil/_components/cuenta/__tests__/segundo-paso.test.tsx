/** Mi perfil › Mi cuenta: activar y quitar el segundo paso (CU-25). */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { conProveedores } from "@/test/proveedores";
import { apiDoble, REAUTENTICACION } from "@/test/respuesta-api";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
const { sesion, refresh } = vi.hoisted(() => ({
  sesion: { mfa: false },
  refresh: vi.fn(() => Promise.resolve()),
}));
vi.mock("@/lib/auth", () => ({
  useSession: () => ({ user: { email: "ana@example.com", mfa_required: sesion.mfa }, isLoading: false, refresh }),
}));

import { useAlta } from "../../../_hooks/use-segundo-factor";
import { ComoEntras } from "../como-entras";

const URI = "otpauth://totp/Outvey:ana%40example.com?secret=JBSWY3DPEHPK3PXP&issuer=Outvey";
const CLAVE = "JBSW Y3DP EHPK 3PXP";
const RECUPERACION = Array.from({ length: 10 }, (_, i) => `${i}`.repeat(16));
const EMPEZAR = "POST /api/v1/auth/totp/setup";
const CONFIRMAR = "POST /api/v1/auth/totp/confirm";
const QUITAR = "DELETE /api/v1/auth/totp";
const REGENERAR = "POST /api/v1/auth/totp/recovery-codes";
let api: ReturnType<typeof apiDoble>;

const boton = (name: string) => screen.getByRole("button", { name });
const pulsar = (name: string) => fireEvent.click(boton(name));
const escribir = (campo: string | RegExp, value: string) =>
  fireEvent.change(screen.getByLabelText(campo), { target: { value } });
const listaDeCodigos = () => screen.queryByRole("list", { name: "Códigos de recuperación" });

const Tarjeta = () => <ComoEntras cuenta={undefined} alta={useAlta()} />;

function montar(mfa = false) {
  sesion.mfa = mfa;
  render(<Tarjeta />, { wrapper: conProveedores() });
}
/** Empieza el alta y espera a la clave. */
async function activar() {
  montar();
  pulsar("Activar");
  expect(await screen.findByText(CLAVE)).toBeInTheDocument();
}

beforeEach(() => {
  api = apiDoble({
    [EMPEZAR]: [200, { otpauth_uri: URI }],
    [CONFIRMAR]: [200, { status: "ok", recovery_codes: RECUPERACION }],
    [QUITAR]: [200, { status: "ok" }],
    [REGENERAR]: [200, { status: "ok", recovery_codes: RECUPERACION }],
  });
  Object.assign(navigator, { clipboard: { writeText: vi.fn().mockResolvedValue(undefined) } });
});

describe("el alta", () => {
  it("sin el segundo paso, lo dice y ofrece activarlo", () => {
    montar();
    expect(screen.getByText("Segundo paso").closest("li")).toHaveTextContent("Sin activar");
    expect(boton("Activar")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Quitar/ })).not.toBeInTheDocument();
  });

  it("al empezar enseña la clave en bloques y copia la clave sin espacios; cancelar no activa nada", async () => {
    await activar();
    expect(api.llamadas(EMPEZAR)).toHaveLength(1);
    pulsar("Copiar clave");
    await waitFor(() => expect(navigator.clipboard.writeText).toHaveBeenCalledWith("JBSWY3DPEHPK3PXP"));
    // En el móvil, el enlace otpauth abre la app con la cuenta ya rellena.
    expect(screen.getByRole("link", { name: /Abrir en la app/ })).toHaveAttribute("href", URI);

    pulsar("Cancelar");
    expect(screen.queryByText(CLAVE)).not.toBeInTheDocument();
    expect(boton("Activar")).toBeInTheDocument();
  });

  it("confirmar con el código enseña los códigos de recuperación una vez", async () => {
    await activar();
    expect(boton("Confirmar")).toBeDisabled();
    escribir(/Código de seis cifras/, "123 456");
    pulsar("Confirmar");

    await waitFor(() => expect(within(listaDeCodigos()!).getAllByRole("listitem")).toHaveLength(10));
    expect(api.llamadas(CONFIRMAR)[0].cuerpo).toEqual({ code: "123456" });
    expect(refresh).toHaveBeenCalled();

    // Ya guardados, desaparecen: no hay forma de volver a pedirlos.
    pulsar("Ya los he guardado");
    expect(listaDeCodigos()).not.toBeInTheDocument();
  });

  it("un código equivocado se dice en línea y deja seguir probando", async () => {
    api.respuestas[CONFIRMAR] = [400, { detail: "Invalid TOTP code" }];
    await activar();
    escribir(/Código de seis cifras/, "000000");
    pulsar("Confirmar");

    expect(await screen.findByText(/El código no es válido/)).toBeInTheDocument();
    expect(screen.getByText(CLAVE)).toBeInTheDocument();
    expect(refresh).not.toHaveBeenCalled();
  });

  it("con la sesión antigua ofrece volver a entrar en vez de decir «sin permiso»", async () => {
    api.respuestas[EMPEZAR] = REAUTENTICACION;
    montar();
    pulsar("Activar");
    expect(await screen.findByRole("button", { name: "Volver a entrar" })).toBeInTheDocument();
    expect(screen.queryByText(/permiso/)).not.toBeInTheDocument();
  });
});

describe("con el segundo paso activo", () => {
  /** Abre «Códigos nuevos» o «Quitar» en la fila. */
  const abrir = (accion: string) => {
    montar(true);
    pulsar(accion);
  };

  it("lo dice y pide un código para quitarlo", async () => {
    abrir("Quitar el segundo paso");
    expect(screen.getByText("Segundo paso").closest("li")).toHaveTextContent("Activado, con tu app de códigos");
    expect(screen.queryByRole("button", { name: "Activar" })).not.toBeInTheDocument();

    expect(boton("Confirmar y quitar")).toBeDisabled();
    escribir(/Código de la app o de recuperación/, "0123-4567-89ab-cdef");
    expect(boton("Confirmar y quitar")).toBeEnabled();
    pulsar("Confirmar y quitar");

    await waitFor(() => expect(refresh).toHaveBeenCalled());
    expect(api.llamadas(QUITAR)[0].cuerpo).toEqual({ code: "0123456789abcdef" });
  });

  it("con un código de la app genera otros de recuperación y dice que los anteriores ya no valen", async () => {
    abrir("Códigos nuevos");
    expect(boton("Generar códigos nuevos")).toBeDisabled();
    // Uno de recuperación no vale aquí: la API lo rechazaría.
    escribir("Código de la app", "0123456789abcdef");
    expect(boton("Generar códigos nuevos")).toBeDisabled();
    escribir("Código de la app", "123 456");
    pulsar("Generar códigos nuevos");

    await waitFor(() => expect(within(listaDeCodigos()!).getAllByRole("listitem")).toHaveLength(10));
    expect(screen.getByText(/Los códigos que tenías ya no valen/)).toBeInTheDocument();
    // El formulario desaparece: el foco pasa a la acción siguiente, no al `body`.
    await waitFor(() => expect(boton("Copiar los diez")).toHaveFocus());
    expect(api.llamadas(REGENERAR)[0].cuerpo).toEqual({ code: "123456" });
    // El segundo factor sigue activo: no hay sesión que refrescar.
    expect(refresh).not.toHaveBeenCalled();
  });

  it.each([
    ["Quitar el segundo paso", "Confirmar y quitar", QUITAR, /Código de la app o de recuperación/],
    ["Códigos nuevos", "Generar códigos nuevos", REGENERAR, "Código de la app"],
  ])("«%s» con un código que no vale lo dice en línea y no cambia nada", async (fila, accion, clave, campo) => {
    api.respuestas[clave] = [400, { detail: "Invalid MFA code" }];
    abrir(fila);
    escribir(campo, "111111");
    pulsar(accion);
    expect(await screen.findByText(/El código no es válido/)).toBeInTheDocument();
    expect(refresh).not.toHaveBeenCalled();
    expect(listaDeCodigos()).not.toBeInTheDocument();
  });
});
