/** `/equipo`: qué pestañas ve cada rol, a cuál se llega con un enlace y que hidrata sin desajustes. */
import { hydrateRoot } from "react-dom/client";
import { renderToString } from "react-dom/server";
import * as React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { AvisoCambiosSinGuardar, type Guardia } from "@/components/aviso-cambios-sin-guardar";

const { organizaciones, activa } = vi.hoisted(() => ({
  organizaciones: {
    data: [] as { id: number; name: string; role: string; is_personal: boolean }[] | undefined,
    isError: false,
  },
  activa: { id: 21, elegida: vi.fn() },
}));

vi.mock("@/hooks/use-organization", () => ({
  useOrganizations: () => organizaciones,
  useActiveOrganizationId: () => activa.id,
}));
vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));
vi.mock("@/components/layout/selector-organizacion", () => ({
  SelectorOrganizacion: ({ alCambiar }: { alCambiar: (cambiar: () => void) => void }) => (
    <button type="button" onClick={() => alCambiar(activa.elegida)}>
      otra organización
    </button>
  ),
}));
vi.mock("../_components/personas/personas-view", () => ({
  PersonasView: ({ onCrearOtra }: { onCrearOtra: () => void }) => (
    <button type="button" onClick={onCrearOtra}>
      crear otra
    </button>
  ),
}));
vi.mock("../_components/empresa/empresa-view", () => ({ EmpresaView: () => <p>a qué concursos llegas</p> }));
/** Lo escrito en él se queda mientras la vista sea la misma, como un borrador o una clave recién creada. */
const Ensayo = () => <input aria-label="ensayo" />;
vi.mock("../_components/metodo/metodo-view", () => ({
  MetodoView: ({ guardia }: { guardia: Guardia }) => {
    const [ensayando, setEnsayando] = React.useState(false);
    return (
      <>
        <p>así vive una oferta</p>
        <Ensayo />
        <button type="button" onClick={() => setEnsayando(true)}>
          ensayar
        </button>
        <AvisoCambiosSinGuardar activo={ensayando} guardia={guardia} />
      </>
    );
  },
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
const abierta = () => screen.getByRole("tab", { selected: true }).textContent;

afterEach(() => {
  organizaciones.data = [];
  organizaciones.isError = false;
  activa.id = 21;
  activa.elegida.mockReset();
  irA("/equipo");
});

describe("EquipoPage — enlace a una pestaña", () => {
  // CU-30 — el aviso de caducidad de un documento abre el perfil de capacidad.
  it("`?tab=organizacion` abre Empresa", async () => {
    fijarRol("owner");
    irA("/equipo?tab=organizacion#capacidad");
    render(<EquipoPage />);

    expect(abierta()).toBe("Empresa");
    expect(await screen.findByText("a qué concursos llegas")).toBeInTheDocument();
  });

  it.each(["pesos", "tareas", "probabilidades", "informe"])(
    "un enlace antiguo a `?tab=organizacion#%s` abre Método, que es donde está ahora",
    async (panel) => {
      fijarRol("member");
      irA(`/equipo?tab=organizacion#${panel}`);
      render(<EquipoPage />);
      expect(abierta()).toBe("Método");
      expect(await screen.findByText("así vive una oferta")).toBeInTheDocument();
    },
  );

  it("una pestaña que no se tiene cae en Personas", () => {
    fijarRol("member");
    irA("/equipo?tab=integraciones");
    render(<EquipoPage />);
    expect(abierta()).toBe("Personas");
  });

  it.each(["owner", "admin"])("`?tab=integraciones` abre Conexiones a un %s", async (role) => {
    fijarRol(role);
    irA("/equipo?tab=integraciones");
    render(<EquipoPage />);

    expect(abierta()).toBe("Conexiones");
    expect(await screen.findByText("webhooks del equipo")).toBeInTheDocument();
  });

  it("cambiar de pestaña la escribe en la URL sin navegar y suelta el panel del enlace", () => {
    fijarRol("owner");
    irA("/equipo?tab=organizacion#capacidad");
    render(<EquipoPage />);
    abrir("Actividad");

    expect(abierta()).toBe("Actividad");
    expect(window.location.search).toBe("?tab=actividad");
    expect(window.location.hash).toBe("");
    expect(router.replace).not.toHaveBeenCalled();
  });

  it("crear otra organización lleva a su alta", () => {
    fijarRol("member");
    render(<EquipoPage />);
    fireEvent.click(screen.getByRole("button", { name: "crear otra" }));
    expect(window.location.href).toMatch(/\?tab=organizacion#nueva-organizacion$/);
  });
});

describe("EquipoPage — pestañas por rol", () => {
  it.each(["owner", "admin"])("un %s ve la actividad y las conexiones del equipo", async (role) => {
    fijarRol(role);
    render(<EquipoPage />);

    abrir("Actividad");
    expect(await screen.findByText("feed de la organización 21")).toBeInTheDocument();
    abrir("Conexiones");
    expect(await screen.findByText("webhooks del equipo")).toBeInTheDocument();
    expect(await screen.findByText("claves de la organización 21")).toBeInTheDocument();
  });

  it.each(["member", "viewer"])("un %s ve la actividad, pero no las conexiones", async (role) => {
    fijarRol(role);
    render(<EquipoPage />);

    abrir("Actividad");
    expect(await screen.findByText("feed de la organización 21")).toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "Conexiones" })).not.toBeInTheDocument();
    expect(screen.queryByText("webhooks del equipo")).not.toBeInTheDocument();
  });

  it("una organización personal no ofrece claves de equipo: la API las rechaza", async () => {
    fijarRol("owner", true);
    render(<EquipoPage />);

    abrir("Conexiones");
    expect(await screen.findByText("webhooks del equipo")).toBeInTheDocument();
    expect(screen.queryByText(/claves de la organización/)).not.toBeInTheDocument();
  });

  it("al perder el permiso de gestión, vuelve a Personas en vez de quedarse en blanco", async () => {
    fijarRol("owner");
    const { rerender } = render(<EquipoPage />);
    abrir("Conexiones");
    expect(await screen.findByText("webhooks del equipo")).toBeInTheDocument();

    fijarRol("member");
    rerender(<EquipoPage />);
    expect(abierta()).toBe("Personas");
    expect(screen.queryByText("webhooks del equipo")).not.toBeInTheDocument();
  });
});

describe("EquipoPage — lo que se deja a medias", () => {
  const pulsar = async (name: string) => fireEvent.click(await screen.findByRole("button", { name }));

  it("con algo sin guardar en Método, cambiar de pestaña o de organización pregunta antes", async () => {
    fijarRol("owner");
    irA("/equipo?tab=metodo");
    render(<EquipoPage />);
    expect(await screen.findByText("así vive una oferta")).toBeInTheDocument();
    await pulsar("ensayar");

    abrir("Actividad");
    await pulsar("Seguir editando");
    expect(abierta()).toBe("Método");
    await pulsar("otra organización");
    expect(activa.elegida).not.toHaveBeenCalled();
    await pulsar("Salir sin guardar");
    expect(activa.elegida).toHaveBeenCalledOnce();

    abrir("Actividad");
    await pulsar("Salir sin guardar");
    expect(abierta()).toBe("Actividad");
    // Fuera de Método ya no hay nada que perder.
    abrir("Personas");
    expect(abierta()).toBe("Personas");
  });

  it.each(["metodo"])("en `?tab=%s`, lo de una organización no sigue en otra", async (pestana) => {
    organizaciones.data = [21, 22].map((id) => ({ id, name: `Equipo ${id}`, role: "owner", is_personal: false }));
    irA(`/equipo?tab=${pestana}`);
    const { rerender } = render(<EquipoPage />);
    fireEvent.change(await screen.findByLabelText("ensayo"), { target: { value: "de la 21" } });

    activa.id = 22;
    rerender(<EquipoPage />);
    expect(await screen.findByLabelText("ensayo")).toHaveValue("");
  });
});

describe("EquipoPage — sin saber qué organización es", () => {
  it("si el listado falla lo dice, y no enseña un equipo vacío", () => {
    organizaciones.data = undefined;
    organizaciones.isError = true;
    render(<EquipoPage />);
    expect(screen.getByText("No se pudo cargar tu organización")).toBeInTheDocument();
  });

  it("con el listado y sin ninguna de las tuyas elegida, pide elegir", () => {
    organizaciones.data = [{ id: 99, name: "Otra", role: "owner", is_personal: false }];
    render(<EquipoPage />);
    expect(screen.getByText("Elige una organización")).toBeInTheDocument();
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
  expect(within(contenedor).getByRole("tab", { name: "Conexiones" })).toBeInTheDocument();

  await act(async () => {
    raiz?.unmount();
  });
  contenedor.remove();
});
