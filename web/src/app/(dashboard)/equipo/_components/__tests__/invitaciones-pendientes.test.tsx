/**
 * El panel de invitaciones solo ocupa sitio cuando hay algo que hacer: con
 * alguna pendiente, o si no se pudieron cargar.
 */
import { QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { jsonResponse } from "@/hooks/__tests__/fetch-call";
import { crearQueryClientDePrueba } from "@/test/query-client";
import type { OrganizationInvitation } from "../../_hooks/use-invitations";
import { InvitacionesPendientes } from "../invitaciones-pendientes";

const INVITACION: OrganizationInvitation = {
  id: 5,
  organization_id: 21,
  email: "ada@ejemplo.es",
  role: "member",
  status: "invited",
  created_at: "2026-12-01T10:00:00Z",
  expires_at: "2026-12-31T10:00:00Z",
};

function pintar(cuerpo: unknown, estado = 200) {
  const fetch = vi.fn(async () => jsonResponse(cuerpo, estado));
  vi.stubGlobal("fetch", fetch);
  const { container } = render(
    <QueryClientProvider client={crearQueryClientDePrueba()}>
      <InvitacionesPendientes organizationId={21} canManage />
    </QueryClientProvider>,
  );
  return { fetch, container };
}

afterEach(() => vi.unstubAllGlobals());

describe("InvitacionesPendientes", () => {
  it("sin ninguna no pinta el panel", async () => {
    const { fetch, container } = pintar([]);
    await waitFor(() => expect(fetch).toHaveBeenCalled());
    await waitFor(() => expect(container).toBeEmptyDOMElement());
  });

  it("si no se pudieron cargar lo dice y deja reintentar", async () => {
    const { fetch } = pintar({ detail: "caída" }, 500);
    expect(await screen.findByText("No se pudieron cargar las invitaciones")).toBeInTheDocument();
    const antes = fetch.mock.calls.length;
    fireEvent.click(screen.getByRole("button", { name: /Reintentar/ }));
    await waitFor(() => expect(fetch.mock.calls.length).toBeGreaterThan(antes));
  });

  it("con la primera, quién es y qué se puede hacer", async () => {
    pintar([INVITACION]);
    expect(await screen.findByText("ada@ejemplo.es")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reenviar" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Revocar" })).toBeInTheDocument();
  });
});
