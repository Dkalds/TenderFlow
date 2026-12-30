/**
 * Qué pide a la API cada botón de una invitación, con el hook real.
 *
 * Cuándo aparece el panel lo fija `_components/__tests__/invitaciones-pendientes.test.tsx`;
 * aquí, que «Reenviar» y «Revocar» no se cruzan ni actúan sobre otra fila.
 */
import { QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { callMethod, callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";
import { crearQueryClientDePrueba } from "@/test/query-client";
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

afterEach(() => vi.unstubAllGlobals());

describe("invitaciones de /equipo", () => {
  it.each([
    ["Reenviar", "POST", "/api/v1/organizations/21/invitations/6/resend"],
    ["Revocar", "DELETE", "/api/v1/organizations/21/invitations/6"],
  ])("«%s» hace %s sobre la invitación de su fila", async (boton, metodo, ruta) => {
    const fetch = vi.fn(async (..._llamada: unknown[]) => jsonResponse(INVITACIONES));
    vi.stubGlobal("fetch", fetch);
    render(
      <QueryClientProvider client={crearQueryClientDePrueba()}>
        <InvitacionesPendientes organizationId={21} canManage />
      </QueryClientProvider>,
    );

    const fila = (await screen.findByText("bea@ejemplo.es")).closest("tr")!;
    expect(callUrl(fetch.mock.calls[0]!)).toBe("/api/v1/organizations/21/invitations");
    fireEvent.click(within(fila).getByRole("button", { name: boton }));

    const mutaciones = () =>
      fetch.mock.calls.filter((c) => callMethod(c) !== "GET").map((c) => [callMethod(c), callUrl(c)]);
    await waitFor(() => expect(mutaciones()).toEqual([[metodo, ruta]]));
  });

  it("el alta explica que quien no tiene cuenta recibe una invitación", () => {
    render(
      <QueryClientProvider client={crearQueryClientDePrueba()}>
        <AnadirMiembroForm organizationId={21} />
      </QueryClientProvider>,
    );

    expect(screen.getByText(/Si no, recibe una invitación por correo/)).toBeInTheDocument();
  });
});
