/** Mi perfil › Mi cuenta: cambiar la contraseña con la actual (CU-19). */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { conProveedores } from "@/test/proveedores";
import { apiDoble } from "@/test/respuesta-api";

const { toast } = vi.hoisted(() => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("@/lib/toast", () => ({ toast }));

import { TIPO_ACTUAL_ERRONEA } from "../../../_hooks/use-cambio-contrasena";
import { CambioContrasena } from "../cambio-contrasena";

const CAMBIAR = "POST /api/v1/auth/password/change";
const ACTUAL = "Actual-2026-Segura";
const NUEVA = "Nueva-2026-Segura";
const cambiada = vi.fn();
let api: ReturnType<typeof apiDoble>;

/** Monta el formulario, lo rellena y lo envía. */
function enviar(actual: string, nueva: string, confirmacion = nueva) {
  render(<CambioContrasena onCambiada={cambiada} />, { wrapper: conProveedores() });
  for (const [etiqueta, value] of [
    ["Contraseña actual", actual],
    ["Contraseña nueva", nueva],
    ["Repite la contraseña nueva", confirmacion],
  ]) {
    fireEvent.change(screen.getByLabelText(etiqueta), { target: { value } });
  }
  // Lo que pasa fuera de esta pantalla se avisa antes de enviar.
  expect(screen.getByText(/se cierran las demás y tus claves de API personales dejan de valer/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Cambiar contraseña" }));
}

beforeEach(() => {
  api = apiDoble({ [CAMBIAR]: [200, { status: "ok" }] });
});

describe("CambioContrasena", () => {
  it("envía la actual y la nueva, sin la confirmación, y se cierra", async () => {
    enviar(ACTUAL, NUEVA);
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("Contraseña cambiada"));
    expect(api.llamadas(CAMBIAR).map(({ cuerpo }) => cuerpo)).toEqual([
      { current_password: ACTUAL, new_password: NUEVA },
    ]);
    await waitFor(() => expect(cambiada).toHaveBeenCalledTimes(1));
  });

  it("no envía si la confirmación no coincide", async () => {
    enviar(ACTUAL, NUEVA, "Otra-2026-Segura");
    expect(await screen.findByText("Las contraseñas no coinciden.")).toBeInTheDocument();
    expect(api.llamadas(CAMBIAR)).toHaveLength(0);
  });

  it("aplica la política del alta a la nueva antes de enviar", async () => {
    enviar(ACTUAL, "sinmayusculas2026");
    expect(await screen.findByText("Tiene que llevar alguna mayúscula.")).toBeInTheDocument();
    expect(screen.getByLabelText("Contraseña nueva")).toHaveAttribute("aria-invalid", "true");
    expect(api.llamadas(CAMBIAR)).toHaveLength(0);
  });

  it("si la actual no es buena lo dice en su campo, con el cursor en él y sin borrar lo demás", async () => {
    const detail = "La contraseña actual no es correcta.";
    api.respuestas[CAMBIAR] = [400, { detail, type: TIPO_ACTUAL_ERRONEA }];
    enviar("Equivocada-2026", NUEVA);
    expect(await screen.findAllByText(detail)).toHaveLength(1);
    const actual = screen.getByLabelText("Contraseña actual");
    expect(actual).toHaveAttribute("aria-invalid", "true");
    expect(actual).toHaveAccessibleDescription(detail);
    await waitFor(() => expect(actual).toHaveFocus());
    expect(toast.success).not.toHaveBeenCalled();
    expect(cambiada).not.toHaveBeenCalled();
    expect(screen.getByLabelText("Contraseña nueva")).toHaveValue(NUEVA);
  });

  it("cualquier otro rechazo de la API se lee junto al botón", async () => {
    api.respuestas[CAMBIAR] = [429, { detail: "Demasiados intentos. Inténtalo más tarde." }];
    enviar(ACTUAL, NUEVA);
    expect(await screen.findByText("Demasiados intentos. Inténtalo más tarde.")).toBeInTheDocument();
    expect(screen.getByLabelText("Contraseña actual")).not.toHaveAttribute("aria-invalid", "true");
  });
});
