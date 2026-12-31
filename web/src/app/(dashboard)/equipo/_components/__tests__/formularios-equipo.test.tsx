/** Los dos formularios de `/equipo` con esquema: alta de organización e invitación de miembro. */
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), warning: vi.fn(), error: vi.fn() } }));

const { crear, anadir } = vi.hoisted(() => ({ crear: vi.fn(), anadir: vi.fn() }));
vi.mock("@/hooks/use-organization", () => ({
  useCreateOrganization: () => ({ mutateAsync: crear, isPending: false }),
  useAddOrganizationMember: () => ({ mutateAsync: anadir, isPending: false }),
}));

import { toast } from "@/lib/toast";
import { AnadirMiembroForm } from "../anadir-miembro-form";
import { CrearOrganizacionForm } from "../crear-organizacion-form";

/** Escribe en el campo, pulsa el botón y devuelve el campo. */
function enviar(etiqueta: string, value: string, boton: RegExp) {
  const campo = screen.getByLabelText(etiqueta);
  fireEvent.change(campo, { target: { value } });
  fireEvent.click(screen.getByRole("button", { name: boton }));
  return campo;
}

describe("CrearOrganizacionForm", () => {
  const enviarNombre = (nombre: string) => enviar("Nombre de la organización", nombre, /Crear organización/);

  it("sin nombre el botón sigue apagado", () => {
    render(<CrearOrganizacionForm />);
    expect(screen.getByRole("button", { name: /Crear organización/ })).toBeDisabled();
    enviarNombre("   ");
    expect(screen.getByRole("button", { name: /Crear organización/ })).toBeDisabled();
  });

  it("manda el nombre recortado, vacía el campo al crear y lleva a la identidad fiscal de la nueva", async () => {
    crear.mockResolvedValue({});
    render(<CrearOrganizacionForm />);
    const campo = enviarNombre("  Equipo Comercial ");

    await waitFor(() => expect(crear).toHaveBeenCalledWith("Equipo Comercial"));
    await waitFor(() => expect(campo).toHaveValue(""));
    expect(toast.success).toHaveBeenCalledWith("Organización creada");
    expect(window.location.href).toMatch(/\/equipo\?tab=organizacion#nif$/);
  });

  it("un nombre de más de 200 caracteres se explica debajo del campo", async () => {
    render(<CrearOrganizacionForm />);
    const campo = enviarNombre("x".repeat(201));

    expect(await screen.findByText("Máximo 200 caracteres.")).toHaveAttribute("id", "new-org-name-error");
    expect(campo).toHaveAttribute("aria-invalid", "true");
    expect(campo).toHaveAttribute("aria-describedby", "new-org-name-error");
    // El error no se cuela en el nombre accesible del campo.
    expect(screen.getByLabelText("Nombre de la organización")).toBe(campo);
    expect(crear).not.toHaveBeenCalled();
  });
});

describe("AnadirMiembroForm", () => {
  const enviarCorreo = (correo: string) => enviar("Correo de la persona", correo, /Añadir/);

  it("un correo mal escrito no llega al backend y queda enlazado al campo", async () => {
    render(<AnadirMiembroForm organizationId={7} />);
    const campo = enviarCorreo("persona-sin-arroba");

    expect(await screen.findByText("Ese correo no parece válido.")).toHaveAttribute("id", "member-email-error");
    expect(campo).toHaveAttribute("aria-describedby", "member-email-error");
    expect(anadir).not.toHaveBeenCalled();
  });

  it.each([
    ["sin cuenta, dice que se ha invitado", { id: 3 }, "Invitación enviada por correo"],
    ["con cuenta, que se ha añadido", { user_id: 5, role: "member" }, "Miembro añadido"],
  ])("manda correo y rol con las claves del DTO; %s", async (_caso, respuesta, aviso) => {
    anadir.mockResolvedValue(respuesta);
    render(<AnadirMiembroForm organizationId={7} />);
    enviarCorreo(" ana@example.test ");

    await waitFor(() => expect(anadir).toHaveBeenCalledWith({ email: "ana@example.test", role: "member" }));
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith(aviso));
  });

  it("si el correo de la invitación no salió, lo dice y manda a «Reenviar»", async () => {
    vi.mocked(toast.success).mockClear();
    anadir.mockResolvedValue({ id: 3, email_sent: false });
    render(<AnadirMiembroForm organizationId={7} />);
    enviarCorreo("ana@example.test");

    await waitFor(() =>
      expect(toast.warning).toHaveBeenCalledWith("Invitación creada, pero el correo no salió", {
        description: expect.stringMatching(/dirección.*«Reenviar».*otro correo/),
      }),
    );
    expect(toast.success).not.toHaveBeenCalled();
  });
});
