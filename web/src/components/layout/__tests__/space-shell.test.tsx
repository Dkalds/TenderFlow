/**
 * El conmutador de vistas de un espacio (`components/layout/space-shell.tsx`).
 * La vista vive en `?vista=` y se escribe con `history.replaceState`, no con el
 * router, que en un dashboard `force-dynamic` pedía un RSC por clic. El doble de
 * `test/navegacion-superficial` reproduce cómo Next lo lleva a `useSearchParams`.
 */
import { describe, it, expect, vi, beforeEach } from "vitest";
import { act, render, screen, renderHook, fireEvent } from "@testing-library/react";
import { CONSOLE_SPACES } from "@/lib/console-spaces";
import { SPACE_VIEWS } from "@/lib/space-views";
import { SpaceShell, useSpaceView } from "@/components/layout/space-shell";
import { irA, router } from "@/test/navegacion-superficial";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

const { registrarEvento } = vi.hoisted(() => ({ registrarEvento: vi.fn() }));
vi.mock("@/lib/analytics", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/analytics")>()),
  registrarEvento,
}));

const espacio = (key: string) => CONSOLE_SPACES.find((space) => space.key === key)!;
const mercado = espacio("mercado");

const query = () => new URLSearchParams(window.location.search);

/** Ninguna petición RSC por clic. */
function sinNavegar() {
  expect(router.replace).not.toHaveBeenCalled();
  expect(router.push).not.toHaveBeenCalled();
}

beforeEach(() => irA("/mercado"));

describe("useSpaceView", () => {
  it.each([
    ["entra por la primera vista sin `?vista=`", "/mercado", "mercado", "panorama"],
    ["respeta la vista pedida si existe", "/mercado?vista=territorio", "mercado", "territorio"],
    ["cae a la primera si la pedida no existe", "/mercado?vista=no-existe", "mercado", "panorama"],
    ["devuelve vista vacía en un espacio sin vistas", "/mercado", "resumen", ""],
  ])("%s", (_caso, ruta, key, vista) => {
    irA(ruta);
    expect(renderHook(() => useSpaceView(espacio(key))).result.current.view).toBe(vista);
  });

  it("cambia de corte sin navegar: la URL y `useSearchParams` llevan la vista, el ámbito sobrevive y queda registrado", () => {
    irA("/mercado?ccaa=MD&vista=panorama");
    const entradas = window.history.length;
    const { result } = renderHook(() => useSpaceView(mercado));

    act(() => result.current.setView("territorio"));

    sinNavegar();
    // En su sitio: mismo path, el resto de la query intacto y sin una entrada de historial más.
    expect(window.location.pathname).toBe("/mercado");
    expect(query().get("vista")).toBe("territorio");
    expect(query().get("ccaa")).toBe("MD");
    expect(window.history.length).toBe(entradas);
    expect(result.current.view).toBe("territorio");
    expect(registrarEvento).toHaveBeenCalledWith("espacio_abierto", {
      espacio: "mercado",
      origen: "conmutador",
      vista: "territorio",
    });
  });

  it("parte de la URL viva: no pisa un parámetro escrito justo antes", () => {
    irA("/mercado?vista=panorama");
    const { result } = renderHook(() => useSpaceView(mercado));

    act(() => {
      // Así escribe `nuqs` el ámbito, y el `useSearchParams` del hook todavía no lo ha visto.
      window.history.replaceState(null, "", "/mercado?vista=panorama&tecnologia=SAP");
      result.current.setView("tecnologias");
    });

    expect(query().get("tecnologia")).toBe("SAP");
    expect(query().get("vista")).toBe("tecnologias");
  });
});

describe("SpaceShell", () => {
  function montar(props: Partial<React.ComponentProps<typeof SpaceShell>> = {}) {
    const { container } = render(
      <SpaceShell spaceKey="mercado" view="panorama" {...props}>
        <p>contenido</p>
      </SpaceShell>,
    );
    return { container, cuerpo: container.querySelector('[data-slot="space-shell-cuerpo"]')! };
  }

  it("el nombre del espacio manda como única cabecera, con su descripción y las acciones de la pantalla", () => {
    montar({ actions: <button>Exportar</button> });
    const titulo = screen.getByRole("heading", { level: 1, name: "Mercado" });
    // La display solo a partir de 16 px (decisión D1), y por encima de los
    // títulos de panel (16 px): si no, la pantalla no tiene titular.
    expect(titulo).toHaveClass("font-display", "text-tf-title", "md:text-tf-display", "font-semibold");
    expect(titulo.className).not.toMatch(/text-\[/);
    expect(screen.getByText(mercado.description)).toHaveClass("text-tf-body", "text-muted-foreground");
    expect(screen.getByRole("button", { name: "Exportar" })).toBeInTheDocument();
    expect(screen.getByText("contenido")).toBeInTheDocument();
  });

  it("con `marco` la cabecera es oscura, sin descripción, y las pestañas funcionan igual", () => {
    const onViewChange = vi.fn();
    const { container } = montar({ marco: true, onViewChange, viewBadges: { territorio: 3 } });
    expect(container.querySelector("header")).toHaveClass("dark", "bg-rail");
    expect(screen.getByRole("heading", { level: 1, name: "Mercado" })).toBeInTheDocument();
    expect(screen.queryByText(mercado.description)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "Territorio 3" }));
    expect(onViewChange).toHaveBeenCalledWith("territorio");
  });

  it("pinta una pestaña por vista, marca la activa y el cuerpo es su panel", () => {
    const { cuerpo } = montar({ view: "territorio" });
    expect(screen.getAllByRole("tab")).toHaveLength(SPACE_VIEWS.mercado.length);
    const activa = screen.getByRole("tab", { name: "Territorio" });
    expect(activa).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tab", { name: "Tecnologías" })).toHaveAttribute("aria-selected", "false");
    expect(screen.getByRole("tabpanel", { name: "Territorio" })).toBe(cuerpo);
    expect(activa).toHaveAttribute("aria-controls", cuerpo.id);
  });

  it("las pestañas siguen el teclado de WAI-ARIA: solo la activa se tabula y las flechas cambian de vista", () => {
    const onViewChange = vi.fn();
    montar({ view: "tecnologias", onViewChange });
    const activa = screen.getByRole("tab", { name: "Tecnologías" });
    expect(activa).toHaveAttribute("tabindex", "0");
    expect(screen.getByRole("tab", { name: "Panorama" })).toHaveAttribute("tabindex", "-1");

    fireEvent.keyDown(activa, { key: "ArrowRight" });
    expect(onViewChange).toHaveBeenLastCalledWith("territorio");
    fireEvent.keyDown(activa, { key: "ArrowLeft" });
    expect(onViewChange).toHaveBeenLastCalledWith("panorama");
    fireEvent.keyDown(activa, { key: "End" });
    expect(onViewChange).toHaveBeenLastCalledWith(SPACE_VIEWS.mercado.at(-1)!.key);
  });

  it("el contador de una vista va en sans con el tinte /10 y forma parte del nombre", () => {
    montar({ spaceKey: "competencia", view: "empresas", viewBadges: { revision: 3 } });
    const contador = screen.getByRole("tab", { name: "Revisión 3" }).querySelector("span")!;
    expect(contador).toHaveTextContent("3");
    expect(contador.className).not.toContain("font-mono");
    expect(contador.className).not.toContain("/16");
  });

  it("pulsar una pestaña la activa sin navegar: URL → `useSearchParams` → conmutador", () => {
    function Espacio() {
      const { view, setView } = useSpaceView(mercado);
      return (
        <SpaceShell spaceKey="mercado" view={view} onViewChange={setView}>
          <p>vista {view}</p>
        </SpaceShell>
      );
    }
    render(<Espacio />);

    fireEvent.click(screen.getByRole("tab", { name: "Tecnologías" }));

    expect(screen.getByRole("tab", { name: "Tecnologías" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText("vista tecnologias")).toBeInTheDocument();
    expect(query().get("vista")).toBe("tecnologias");
    sinNavegar();
  });

  it("no revienta si nadie escucha el cambio de vista", () => {
    montar();
    expect(() => fireEvent.click(screen.getByRole("tab", { name: "Tecnologías" }))).not.toThrow();
  });

  it.each([
    ["de una sola vista", "resumen"],
    ["desconocido", "no-existe"],
  ])("omite el conmutador en un espacio %s", (_caso, spaceKey) => {
    montar({ spaceKey, view: undefined });
    expect(screen.queryByRole("tablist")).not.toBeInTheDocument();
    expect(screen.getByText("contenido")).toBeInTheDocument();
  });

  // `relative` en todos: sin él, los `sr-only` y los `<select>` ocultos de Radix
  // cuelgan del viewport y alargan el documento (lo mide `e2e/responsive.spec.ts`).
  it("con pestañas scrollea el cuerpo y el filete es la base de las pestañas", () => {
    const { container, cuerpo } = montar();
    expect(cuerpo).toHaveClass("relative", "overflow-y-auto");
    expect(container.querySelector("header")).toHaveClass("border-b");
  });

  it("sin bleed ni pestañas no hay borde duro: el separador es el borde de scroll, apagado en el tope", () => {
    const { container, cuerpo } = montar({ spaceKey: "resumen", view: undefined });
    expect(cuerpo).toHaveClass("relative", "overflow-y-auto");
    expect(container.querySelector("header")).not.toHaveClass("border-b");
    expect(container.querySelector("[data-scroll-edge]")).toHaveAttribute("data-scroll-edge", "off");
    expect(cuerpo.firstElementChild).toHaveAttribute("data-scroll-edge-sentinel");
  });

  it("con bleed la pantalla gobierna su scroll: borde duro y sin el de scroll", () => {
    const { container, cuerpo } = montar({ bleed: true });
    expect(cuerpo).toHaveClass("relative", "overflow-hidden");
    expect(container.querySelector("header")).toHaveClass("border-b");
    expect(container.querySelector("[data-scroll-edge]")).toBeNull();
    expect(container.querySelector("[data-scroll-edge-sentinel]")).toBeNull();
  });
});
