/** `/equipo`: qué pestañas ve cada rol, a cuál se llega con un enlace y que hidrata sin desajustes. */
import { hydrateRoot } from "react-dom/client";
import { renderToString } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, within } from "@testing-library/react";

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

function fijarRol(role: string, is_personal = false) {
  organizaciones.data = [{ id: 21, name: "Equipo SAP", role, is_personal }];
}

const abrir = (pestana: string) => fireEvent.click(screen.getByRole("tab", { name: pestana }));

afterEach(() => {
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

describe("EquipoPage — pestañas por rol", () => {
  it.each(["owner", "admin"])("un %s ve la actividad y las integraciones del equipo", async (role) => {
    fijarRol(role);
    render(<EquipoPage />);

    abrir("Actividad");
    expect(await screen.findByText("feed de la organización 21")).toBeInTheDocument();
    abrir("Integraciones");
    expect(await screen.findByText("webhooks del equipo")).toBeInTheDocument();
    expect(await screen.findByText("claves de la organización 21")).toBeInTheDocument();
  });

  it.each(["member", "viewer"])("un %s ve la actividad, pero no las integraciones", async (role) => {
    fijarRol(role);
    render(<EquipoPage />);

    abrir("Actividad");
    expect(await screen.findByText("feed de la organización 21")).toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "Integraciones" })).not.toBeInTheDocument();
    expect(screen.queryByText("webhooks del equipo")).not.toBeInTheDocument();
  });

  it("una organización personal no ofrece claves de equipo: la API las rechaza", async () => {
    fijarRol("owner", true);
    render(<EquipoPage />);

    abrir("Integraciones");
    expect(await screen.findByText("webhooks del equipo")).toBeInTheDocument();
    expect(screen.queryByText(/claves de la organización/)).not.toBeInTheDocument();
  });

  it("al perder el permiso de gestión, vuelve a Miembros en vez de quedarse en blanco", async () => {
    fijarRol("owner");
    const { rerender } = render(<EquipoPage />);
    abrir("Integraciones");
    expect(await screen.findByText("webhooks del equipo")).toBeInTheDocument();

    fijarRol("member");
    rerender(<EquipoPage />);
    expect(screen.getByRole("tab", { name: "Miembros" })).toHaveAttribute("aria-selected", "true");
    expect(screen.queryByText("webhooks del equipo")).not.toBeInTheDocument();
  });
});

// El servidor nunca sabe el rol y el navegador suele tenerlo ya en caché al
// hidratar: pintar la pestaña antes de tiempo es un React #418 en cada carga.
it("EquipoPage hidrata sin desajustes con el rol ya en caché y pinta la pestaña después", async () => {
  const contenedor = document.createElement("div");
  contenedor.innerHTML = renderToString(<EquipoPage />);
  document.body.appendChild(contenedor);
  fijarRol("owner");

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
