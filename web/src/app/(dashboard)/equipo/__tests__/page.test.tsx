/**
 * `/equipo` monta los webhooks del equipo (cola de S4.2).
 *
 * `WebhooksEquipoView` existía, con alta, ping e historial, y ninguna pantalla
 * la montaba: los webhooks salieron de `/ops` y no llegaron a ningún sitio. Lo
 * que fija este suite es el reparto de permisos de la pestaña: la ven `owner` y
 * `admin`, y un `member` ni siquiera ve el disparador.
 */
import { hydrateRoot } from "react-dom/client";
import { renderToString } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";

const { organizaciones } = vi.hoisted(() => ({
  organizaciones: {
    data: [] as { id: number; name: string; role: string; is_personal: boolean }[],
  },
}));

vi.mock("@/hooks/use-organization", () => ({
  useOrganizations: () => organizaciones,
  useActiveOrganizationId: () => 21,
  useOrganizationStore: (selector: (state: { setActiveOrganizationId: () => void }) => unknown) =>
    selector({ setActiveOrganizationId: vi.fn() }),
}));
vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));
vi.mock("../_components/crear-organizacion", () => ({ CrearOrganizacion: () => null }));
vi.mock("../_components/invitaciones-pendientes", () => ({ InvitacionesPendientes: () => null }));
vi.mock("../_components/matriz-permisos", () => ({ MatrizPermisos: () => null }));
vi.mock("../_components/miembros-card", () => ({ MiembrosCard: () => <p>miembros</p> }));
vi.mock("../_components/organizacion-tab", () => ({
  OrganizacionTab: () => <p>perfil de capacidad</p>,
}));
vi.mock("../../ops/_components/webhooks-view", () => ({
  WebhooksEquipoView: () => <p>webhooks del equipo</p>,
}));
vi.mock("../_components/claves-organizacion-card", () => ({
  ClavesOrganizacionCard: ({ organizationId }: { organizationId: number }) => (
    <p>claves de la organización {organizationId}</p>
  ),
}));
// Comparte pestaña con el feed y pide datos: sin simular, falla en cuanto carga.
vi.mock("../_components/auditoria-organizacion-card", () => ({ AuditoriaOrganizacionCard: () => null }));
vi.mock("../../direccion/_components/actividad-equipo", () => ({
  ActividadEquipo: ({ organizationId }: { organizationId: number | null }) => (
    <p>feed de la organización {organizationId}</p>
  ),
}));

import EquipoPage from "@/app/(dashboard)/equipo/page";
import { irA, router } from "@/test/navegacion-superficial";

function fijarRol(role: string) {
  organizaciones.data = [{ id: 21, name: "Equipo SAP", role, is_personal: false }];
}

afterEach(() => {
  cleanup();
  organizaciones.data = [];
  irA("/equipo");
});

describe("EquipoPage — enlace a una pestaña", () => {
  // CU-30 — el aviso de caducidad de un documento abre el perfil de capacidad.
  it("`?tab=organizacion` abre la pestaña Organización", async () => {
    fijarRol("owner");
    irA("/equipo?tab=organizacion");
    render(<EquipoPage />);

    expect(screen.getByRole("tab", { name: "Organización" })).toHaveAttribute("aria-selected", "true");
    expect(await screen.findByText("perfil de capacidad")).toBeInTheDocument();
  });

  it("una pestaña desconocida cae en Miembros", () => {
    fijarRol("member");
    irA("/equipo?tab=integraciones");
    render(<EquipoPage />);

    expect(screen.getByRole("tab", { name: "Miembros" })).toHaveAttribute("aria-selected", "true");
  });

  it.each(["owner", "admin"])("`?tab=integraciones` abre Integraciones a un %s", async (role) => {
    fijarRol(role);
    irA("/equipo?tab=integraciones");
    render(<EquipoPage />);

    expect(screen.getByRole("tab", { name: "Integraciones" })).toHaveAttribute("aria-selected", "true");
    expect(await screen.findByText("webhooks del equipo")).toBeInTheDocument();
  });

  it("cambiar de pestaña la escribe en la URL sin navegar y suelta el panel del enlace", () => {
    fijarRol("owner");
    irA("/equipo?tab=organizacion#capacidad");
    render(<EquipoPage />);

    fireEvent.click(screen.getByRole("tab", { name: "Actividad" }));

    expect(screen.getByRole("tab", { name: "Actividad" })).toHaveAttribute("aria-selected", "true");
    expect(window.location.search).toBe("?tab=actividad");
    expect(window.location.hash).toBe("");
    expect(router.replace).not.toHaveBeenCalled();
  });
});

describe("EquipoPage — pestaña Integraciones", () => {
  it.each(["owner", "admin"])("un %s ve la pestaña y monta los webhooks del equipo", async (role) => {
    fijarRol(role);
    render(<EquipoPage />);

    fireEvent.click(screen.getByRole("tab", { name: "Integraciones" }));
    // `findBy`: la vista entra por `next/dynamic`, así que no está montada en
    // el mismo tick que el cambio de pestaña.
    expect(await screen.findByText("webhooks del equipo")).toBeInTheDocument();
    expect(await screen.findByText("claves de la organización 21")).toBeInTheDocument();
  });

  it("una organización personal no ofrece claves de equipo: la API las rechaza", async () => {
    organizaciones.data = [{ id: 21, name: "Personal", role: "owner", is_personal: true }];
    render(<EquipoPage />);

    fireEvent.click(screen.getByRole("tab", { name: "Integraciones" }));
    expect(await screen.findByText("webhooks del equipo")).toBeInTheDocument();
    expect(screen.queryByText(/claves de la organización/)).not.toBeInTheDocument();
  });

  it("al perder el permiso de gestión, vuelve a Miembros en vez de quedarse en blanco", async () => {
    fijarRol("owner");
    const { rerender } = render(<EquipoPage />);
    fireEvent.click(screen.getByRole("tab", { name: "Integraciones" }));
    expect(await screen.findByText("webhooks del equipo")).toBeInTheDocument();

    fijarRol("member");
    rerender(<EquipoPage />);
    expect(screen.getByRole("tab", { name: "Miembros" })).toHaveAttribute("aria-selected", "true");
    expect(screen.queryByText("webhooks del equipo")).not.toBeInTheDocument();
  });

  it.each(["member", "viewer"])("un %s no ve la pestaña", (role) => {
    fijarRol(role);
    render(<EquipoPage />);

    expect(screen.queryByRole("tab", { name: "Integraciones" })).not.toBeInTheDocument();
    expect(screen.queryByText("webhooks del equipo")).not.toBeInTheDocument();
  });
});

describe("EquipoPage — pestaña Actividad (F4.5)", () => {
  // Un `member` también: el feed vivía sólo en Dirección (owner/admin) y el
  // backend ya lo acota por rol, así que la pantalla no tiene nada que ocultar.
  it.each(["owner", "admin", "member"])("un %s ve el feed de la organización activa", async (role) => {
    fijarRol(role);
    render(<EquipoPage />);

    fireEvent.click(screen.getByRole("tab", { name: "Actividad" }));
    expect(await screen.findByText("feed de la organización 21")).toBeInTheDocument();
  });
});

describe("EquipoPage — hidratación", () => {
  // El servidor nunca sabe el rol (la organización activa vive en
  // `localStorage`), y el navegador suele tenerlo ya al hidratar: el marco pide
  // `/organizations` antes de que se revele la página. La pestaña dependiente
  // del rol solo existía en el cliente: React #418 en cada carga y el HTML del
  // servidor tirado.
  it("hidrata sin desajustes con el rol ya en caché y pinta la pestaña después", async () => {
    const html = renderToString(<EquipoPage />);
    fijarRol("owner");
    const contenedor = document.createElement("div");
    contenedor.innerHTML = html;
    document.body.appendChild(contenedor);

    const erroresRecuperables = vi.fn();
    let raiz: ReturnType<typeof hydrateRoot> | undefined;
    await act(async () => {
      raiz = hydrateRoot(contenedor, <EquipoPage />, { onRecoverableError: erroresRecuperables });
    });

    expect(erroresRecuperables).not.toHaveBeenCalled();
    expect(within(contenedor).getByRole("tab", { name: "Integraciones" })).toBeInTheDocument();

    await act(async () => {
      raiz?.unmount();
    });
    contenedor.remove();
  });
});
