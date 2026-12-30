/**
 * El 403 de «vuelve a entrar» no es un 403 de permiso: las acciones sensibles
 * exigen una sesión reciente y la consola ofrece volver a entrar.
 */
import { expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

const { apiMutate, reportError } = vi.hoisted(() => ({ apiMutate: vi.fn(), reportError: vi.fn() }));
vi.mock("@/lib/api-client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api-client")>()),
  apiMutate,
}));
vi.mock("@/lib/report-error", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/report-error")>()),
  reportError,
}));

import { ApiError } from "@/lib/api-client";
import { AvisoReautenticacion } from "@/components/console/aviso-reautenticacion";
import { destinoTrasVolver, pideReautenticacion, TIPO_REAUTENTICACION, volverAEntrar } from "@/lib/reautenticacion";

it.each([
  ["el 403 de sesión antigua, por su tipo", new ApiError(403, "Reauthenticate…", TIPO_REAUTENTICACION), true],
  ["un 403 de permiso", new ApiError(403, "Admin required."), false],
  ["otro estado con ese tipo", new ApiError(400, "x", TIPO_REAUTENTICACION), false],
  ["un Error cualquiera", new Error("x"), false],
  ["null", null, false],
])("pideReautenticacion ante %s: %s", (_caso, error, pide) => {
  expect(pideReautenticacion(error)).toBe(pide);
});

it("destinoTrasVolver vuelve a la misma pantalla y vista tras entrar", () => {
  expect(destinoTrasVolver("/ajustes", "?vista=seguridad")).toBe("/login?redirect=%2Fajustes%3Fvista%3Dseguridad");
});

it("si el logout falla, volverAEntrar lo reporta y lleva al login igualmente", async () => {
  const fallo = new ApiError(503, "Arrancando");
  apiMutate.mockRejectedValueOnce(fallo);
  const irA = vi.fn();

  await volverAEntrar(irA);

  expect(reportError).toHaveBeenCalledWith("volverAEntrar.logout", fallo);
  expect(irA).toHaveBeenCalledWith(expect.stringMatching(/^\/login\?redirect=/));
});

it("el aviso explica el motivo y cierra la sesión antes de llevar al login", async () => {
  apiMutate.mockResolvedValue({ detail: "Logged out" });
  const irA = vi.fn();
  render(<AvisoReautenticacion accion="activar la verificación en dos pasos" irA={irA} />);

  expect(screen.getByText(/Vuelve a entrar para activar la verificación en dos pasos/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Volver a entrar" }));

  await waitFor(() => expect(irA).toHaveBeenCalledWith(expect.stringMatching(/^\/login\?redirect=/)));
  // Sin cerrar la sesión, el login ofrecería «Continuar» con la misma sesión antigua.
  expect(apiMutate).toHaveBeenCalledWith("POST", "/api/v1/auth/logout");
});
