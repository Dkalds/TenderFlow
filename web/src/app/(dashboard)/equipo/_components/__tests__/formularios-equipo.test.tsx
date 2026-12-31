/** El alta de una organización. */
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const { crear } = vi.hoisted(() => ({ crear: vi.fn() }));
vi.mock("@/hooks/use-organization", () => ({
  useCreateOrganization: () => ({ mutateAsync: crear, isPending: false }),
}));

import { toast } from "@/lib/toast";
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
