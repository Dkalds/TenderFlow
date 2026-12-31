/**
 * Qué pide a la API cada botón de una invitación, con el hook real.
 *
 * Cuándo aparece el panel lo fija `_components/__tests__/invitaciones-pendientes.test.tsx`;
 * aquí, que «Reenviar» y «Revocar» no se cruzan ni actúan sobre otra fila.
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { toast } from "@/lib/toast";
import { conProveedores } from "@/test/proveedores";
import { apiResponde, escrituras, pedidas, servir } from "@/test/respuesta-api";
import { AnadirMiembroForm } from "../_components/anadir-miembro-form";
import { InvitacionesPendientes } from "../_components/invitaciones-pendientes";
import type { OrganizationInvitation } from "../_hooks/use-invitations";

function invitacion(id: number, email: string): OrganizationInvitation {
  return {
    id,
    organization_id: 21,
    email,
    role: "member",
    status: "invited",
    created_at: "2026-12-01T10:00:00Z",
    expires_at: "2026-12-31T10:00:00Z",
  };
}

const INVITACIONES = [invitacion(5, "ada@ejemplo.es"), invitacion(6, "bea@ejemplo.es")];

describe("invitaciones de /equipo", () => {
  it.each([
    ["Reenviar", "POST", "/api/v1/organizations/21/invitations/6/resend"],
    ["Revocar", "DELETE", "/api/v1/organizations/21/invitations/6"],
  ])("«%s» hace %s sobre la invitación de su fila", async (boton, metodo, ruta) => {
    const api = apiResponde(200, INVITACIONES);
    render(<InvitacionesPendientes organizationId={21} canManage />, { wrapper: conProveedores() });

    const fila = (await screen.findByText("bea@ejemplo.es")).closest("tr")!;
    expect(pedidas(api)).toEqual(["GET /api/v1/organizations/21/invitations"]);
    fireEvent.click(within(fila).getByRole("button", { name: boton }));

    await waitFor(() =>
      expect(escrituras(api).map(([suMetodo, suRuta]) => [suMetodo, suRuta])).toEqual([[metodo, ruta]]),
    );
  });

  it.each([
    [true, "success", "Invitación reenviada"],
    [false, "warning", "El correo no salió"],
  ] as const)("al reenviar con email_sent=%s dice «%3$s»", async (email_sent, tono, texto) => {
    const aviso = vi.spyOn(toast, tono);
    servir((_url, metodo) => (metodo === "GET" ? [INVITACIONES[0]] : { ...INVITACIONES[0], email_sent }));
    render(<InvitacionesPendientes organizationId={21} canManage />, { wrapper: conProveedores() });

    fireEvent.click(await screen.findByRole("button", { name: "Reenviar" }));

    await waitFor(() => expect(aviso.mock.calls[0]?.[0]).toBe(texto));
    if (email_sent) return;
    // A una dirección que rebotó no se le vuelve a escribir: esperar no lo arregla.
    const { description } = aviso.mock.calls[0]?.[1] as { description: string };
    expect(description).toMatch(/dirección.*otro correo/);
    expect(description).not.toMatch(/rato|más tarde/);
  });

  it("el alta explica que quien no tiene cuenta recibe una invitación", () => {
    render(<AnadirMiembroForm organizationId={21} />, { wrapper: conProveedores() });

    expect(screen.getByText(/Si no, recibe una invitación por correo/)).toBeInTheDocument();
  });
});
