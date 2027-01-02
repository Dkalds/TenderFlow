/**
 * El rail de espacios (`components/layout/console-rail.tsx`): están todos los
 * espacios que cada quien puede ver, y una ruta heredada marca activo el que la
 * absorbió.
 */
import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent, waitFor, within } from "@testing-library/react";
import { CONSOLE_SPACES } from "@/lib/console-spaces";
import { conProveedores } from "@/test/proveedores";

const { estado, initDensity, setActiveOrganizationId } = vi.hoisted(() => ({
  estado: { ruta: "/resumen", admin: true, organizacion: { id: 1, name: "Acme", role: "admin", is_personal: false } },
  initDensity: vi.fn(),
  setActiveOrganizationId: vi.fn(),
}));

vi.mock("next/navigation", () => ({ usePathname: () => estado.ruta }));
vi.mock("next-themes", () => ({ useTheme: () => ({ theme: "light", setTheme: vi.fn() }) }));
vi.mock("@/hooks/use-admin", () => ({ useAdmin: () => estado.admin }));
vi.mock("@/lib/filters", () => ({ useWithFilters: () => (path: string) => path }));
vi.mock("@/lib/density", () => ({
  useDensity: () => ({ compact: false, toggleCompact: vi.fn() }),
  initDensity,
}));
vi.mock("@/hooks/use-organization", () => ({
  useOrganizations: () => ({
    isLoading: false,
    data: [estado.organizacion, { id: 7, name: "Beta", role: "viewer", is_personal: false }],
  }),
  useActiveOrganizationId: () => estado.organizacion.id,
  useOrganizationStore: (selector: (s: unknown) => unknown) => selector({ setActiveOrganizationId }),
}));
vi.mock("@/lib/api-client", () => ({ apiMutate: vi.fn() }));
vi.mock("@/components/push-al-dia", () => ({ PushAlDia: () => <p>avisos push al día</p> }));
vi.mock("@/lib/report-error", () => ({ reportError: vi.fn() }));
vi.mock("@/hooks/use-avisos", () => ({
  useAvisos: () => ({ data: { sin_leer: 0 } }),
  useMarcarLeidos: () => ({ mutate: vi.fn() }),
}));

import { ConsoleRail, RAIL_WIDTH } from "@/components/layout/console-rail";
import { apiMutate } from "@/lib/api-client";
import { quienActivoPush, recordarPush } from "@/lib/avisos-push";

const ACME = estado.organizacion;

/** Monta el rail y devuelve el de escritorio y la barra superior de móvil. */
function montar({ ruta = "/resumen", admin = true, organizacion = ACME } = {}) {
  Object.assign(estado, { ruta, admin, organizacion });
  const { container } = render(<ConsoleRail />, { wrapper: conProveedores() });
  return {
    container,
    rail: screen.getByRole("navigation", { name: "Espacios" }),
    movil: container.querySelector<HTMLElement>('[data-slot="barra-superior-movil"]')!,
  };
}

/** Los espacios enlazados: todos los enlaces del rail menos el monograma. */
const espacios = (rail: HTMLElement) =>
  within(rail)
    .getAllByRole("link")
    .filter((enlace) => enlace.getAttribute("aria-label") !== "Outvey · ir al resumen");

describe("ConsoleRail", () => {
  it("enlaza todos los espacios cuando eres admin, con su nombre a la vista y nada oculto", () => {
    const { rail } = montar();
    expect(espacios(rail)).toHaveLength(CONSOLE_SPACES.length);
    for (const space of CONSOLE_SPACES) {
      const enlace = within(rail).getByRole("link", { name: space.label });
      expect(enlace).toHaveAttribute("href", `/${space.slug}`);
      // El nombre accesible es el texto visible (WCAG 2.5.3), sin códigos ni `sr-only` de apoyo.
      expect(enlace).toHaveTextContent(new RegExp(`^${space.label}$`));
      expect(enlace.querySelector(".sr-only, .font-mono")).toBeNull();
    }
  });

  it("esconde a quien no es admin los espacios con `visibility: admin`, y sólo ésos", () => {
    const { rail } = montar({ admin: false });
    const visibles = CONSOLE_SPACES.filter((space) => space.visibility !== "admin").map((space) => space.label);
    expect(
      espacios(rail)
        .map((enlace) => enlace.textContent)
        .sort(),
    ).toEqual(visibles.sort());
  });

  // La API responde 403 en `/pursuits/direccion` a quien no dirige la organización.
  it.each([
    ["la propietaria de un equipo ve", false, { ...ACME, role: "owner" }, true],
    ["un miembro no ve", false, { ...ACME, role: "member" }, false],
    ["un lector no ve", false, { ...ACME, role: "viewer" }, false],
    ["en la organización personal no hay", false, { id: 9, name: "Personal", role: "owner", is_personal: true }, false],
    ["el administrador de la plataforma ve", true, { ...ACME, role: "viewer" }, true],
  ])("%s Dirección", (_quien, admin, organizacion, visible) => {
    const { rail } = montar({ admin, organizacion });
    expect(within(rail).queryAllByRole("link", { name: "Dirección" })).toHaveLength(visible ? 1 : 0);
    // Dirigir una organización no abre la administración de la plataforma.
    expect(within(rail).queryAllByRole("link", { name: "Administración" })).toHaveLength(admin ? 1 : 0);
  });

  it("trae a la vista el destino activo al entrar y al cambiar de espacio", () => {
    // jsdom no lo implementa.
    const traer = vi.fn();
    HTMLElement.prototype.scrollIntoView = traer;
    try {
      Object.assign(estado, { ruta: "/equipo", admin: true, organizacion: ACME });
      const { rerender } = render(<ConsoleRail />, { wrapper: conProveedores() });
      expect(traer.mock.contexts.map((el) => (el as HTMLElement).textContent)).toEqual(["Equipo"]);

      estado.ruta = "/mi-perfil";
      rerender(<ConsoleRail />);
      expect((traer.mock.contexts.at(-1) as HTMLElement).textContent).toBe("Mi perfil");
      expect(traer).toHaveBeenLastCalledWith({ block: "nearest" });
    } finally {
      delete (HTMLElement.prototype as Partial<HTMLElement>).scrollIntoView;
    }
  });

  it.each([
    ["/radar", ["Radar"]],
    // Ruta heredada: el espacio que la absorbió.
    ["/tendencias", ["Mercado"]],
    // Por el primer segmento.
    ["/oportunidades/p-1", ["Oportunidades"]],
    ["/login", []],
  ])("en %s marca activo %j", (ruta, activos) => {
    const { rail } = montar({ ruta });
    const marcados = espacios(rail).filter((enlace) => enlace.hasAttribute("aria-current"));
    expect(marcados.map((enlace) => enlace.textContent)).toEqual(activos);
    for (const enlace of marcados) expect(enlace).toHaveAttribute("aria-current", "page");
  });

  it("el rail es una superficie sólida, mide RAIL_WIDTH sin atributo style (C2.8) y su monograma vuelve al resumen", () => {
    const { rail } = montar({ ruta: "/detalle" });
    // En rem: con la letra del navegador agrandada, «Oportunidades» no se corta.
    expect(rail).toHaveClass("bg-rail", `w-[${RAIL_WIDTH / 16}rem]`);
    expect(rail.className).not.toMatch(/gradient/);
    expect(rail).not.toHaveAttribute("style");
    const marca = within(rail).getByRole("link", { name: "Outvey · ir al resumen" });
    expect(marca).toHaveAttribute("href", "/resumen");
    expect(marca.querySelector("svg")).toHaveAttribute("aria-hidden", "true");
  });

  it("la barra móvil lleva la marca, buscar, la campana y la cuenta, sin hamburguesa, vidrio ni separador", () => {
    const { container, movil } = montar();
    expect(movil).toHaveClass("md:hidden", "bg-rail");
    expect(within(movil).getByText("Outvey")).toHaveClass("font-display", "text-tf-lede");
    for (const name of ["Buscar", /^Notificaciones/, "Menú de cuenta"]) {
      expect(within(movil).getByRole("button", { name })).toBeInTheDocument();
    }
    expect(screen.queryByRole("button", { name: "Abrir navegación" })).not.toBeInTheDocument();
    // El corte con el contenido lo dibuja la barra de ámbito, que va debajo.
    expect(movil.className).not.toMatch(/tf-glass|border-b/);
    expect(container.querySelector("[data-scroll-edge]")).toBeNull();
  });

  it("aplica la densidad guardada y abre la cuenta con su selector de organización", { timeout: 30_000 }, async () => {
    montar();
    expect(initDensity).toHaveBeenCalled();
    // Uno por superficie: el de escritorio y el de la barra móvil.
    const menus = screen.getAllByRole("button", { name: "Menú de cuenta" });
    expect(menus).toHaveLength(2);

    fireEvent.keyDown(menus[0], { key: "Enter" });
    // Opciones del propio menú: a un `Select` metido en él no llegaban las flechas.
    const grupo = within(await screen.findByRole("group", { name: "Organización activa" }, { timeout: 15_000 }));
    const acme = grupo.getByRole("menuitemradio", { name: "Acme Administrador" });
    expect(acme).toBeChecked();
    await waitFor(() => expect(acme).toHaveFocus());
    fireEvent.click(grupo.getByRole("menuitemradio", { name: "Beta Solo lectura" }));
    expect(setActiveOrganizationId).toHaveBeenCalledExactlyOnceWith(7);
    // Nadie ha activado los avisos push en este navegador.
    expect(screen.queryByText("avisos push al día")).not.toBeInTheDocument();
  });

  it("pone al día los avisos push de quien los activó, y los quita al cerrar la sesión", async () => {
    recordarPush("1");
    montar();
    fireEvent.pointerDown(screen.getAllByRole("button", { name: "Menú de cuenta" })[0]);
    expect((await screen.findAllByText("avisos push al día", {}, { timeout: 15_000 })).length).toBeGreaterThan(0);

    fireEvent.click(await screen.findByRole("menuitem", { name: "Cerrar sesión" }));
    await waitFor(() => expect(apiMutate).toHaveBeenCalledWith("POST", "/api/v1/auth/logout"));
    expect(quienActivoPush()).toBeNull();
  }, 30_000);
});
