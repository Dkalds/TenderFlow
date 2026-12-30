/**
 * La barra inferior de móvil (`components/layout/barra-inferior.tsx`): no se
 * pierde ningún espacio y se sabe dónde se está aunque no tenga botón propio.
 */
import { describe, it, expect, vi, afterEach } from "vitest";
import { render, screen, fireEvent, within } from "@testing-library/react";
import { CONSOLE_SPACES, isSpaceVisible } from "@/lib/console-spaces";

const { ruta, acceso, registrarEvento } = vi.hoisted(() => ({
  ruta: { actual: "/radar" },
  // Sin admin ni organización que dirigir: los espacios `core`.
  acceso: { isAdmin: false, gestionaOrganizacion: false },
  registrarEvento: vi.fn(),
}));

vi.mock("next/navigation", () => ({ usePathname: () => ruta.actual }));
vi.mock("@/lib/filters", () => ({ useWithFilters: () => (path: string) => path }));
vi.mock("@/lib/analytics", () => ({ registrarEvento }));
vi.mock("@/hooks/use-acceso-espacios", () => ({ useAccesoEspacios: () => acceso }));

import { BarraInferior, ESPACIOS_BARRA_INFERIOR } from "@/components/layout/barra-inferior";

const montar = (pathname: string) => {
  ruta.actual = pathname;
  render(<BarraInferior />);
  return screen.getByRole("navigation", { name: "Navegación principal" });
};

/** Los destinos con `aria-current`, y el valor que llevan. */
const activos = (nav: HTMLElement) =>
  within(nav)
    .getAllByRole("link")
    .filter((enlace) => enlace.hasAttribute("aria-current"))
    .map((enlace) => [enlace.textContent, enlace.getAttribute("aria-current")]);

afterEach(() => registrarEvento.mockClear());

describe("BarraInferior", () => {
  it("lleva fijos los cuatro espacios del triaje y «Más», y solo existe por debajo de md", () => {
    const nav = montar("/radar");
    expect(nav).toHaveClass("md:hidden");
    expect(
      within(nav)
        .getAllByRole("link")
        .map((enlace) => enlace.textContent),
    ).toEqual(Object.values(ESPACIOS_BARRA_INFERIOR));
    // El nombre accesible es el del espacio, igual que en la hoja «Más».
    expect(within(nav).getByRole("link", { name: "Mi Watchlist" })).toHaveTextContent("Watchlist");
    expect(within(nav).getByRole("button", { name: "Más" })).toHaveAttribute("aria-haspopup", "dialog");
  });

  it.each([
    ["/mi-pipeline", "Agenda"],
    ["/radar", "Radar"],
  ])("en %s marca %s y solo ese", (pathname, espacio) => {
    expect(activos(montar(pathname))).toEqual([[espacio, "page"]]);
  });

  it.each([
    ["/mercado", "Mercado"],
    // Subruta: el espacio sale del primer segmento.
    ["/oportunidades/1", "Oportunidades"],
  ])("en %s, sin botón propio, el activo es «Más» y se dice, no solo se pinta", (pathname, espacio) => {
    const nav = montar(pathname);
    expect(activos(nav)).toEqual([]);
    expect(within(nav).getByRole("button", { name: `Más, estás en ${espacio}` })).toHaveClass("text-foreground");
  });

  it("«Más» abre todos los espacios visibles, con el activo marcado", { timeout: 30_000 }, async () => {
    fireEvent.click(within(montar("/mercado")).getByRole("button", { name: /^Más/ }));
    // La hoja llega con `next/dynamic` al abrirse.
    const hoja = await screen.findByRole("navigation", { name: "Navegación móvil" }, { timeout: 15_000 });
    const visibles = CONSOLE_SPACES.filter((space) => isSpaceVisible(space, acceso));
    expect(within(hoja).getAllByRole("link")).toHaveLength(visibles.length);
    expect(within(hoja).getByRole("link", { name: "Mercado" })).toHaveAttribute("aria-current", "page");
  });

  it("mide la navegación desde la barra con su propio origen", () => {
    fireEvent.click(within(montar("/resumen")).getByRole("link", { name: "Radar" }));
    expect(registrarEvento).toHaveBeenCalledWith("espacio_abierto", { espacio: "radar", origen: "barra_inferior" });
  });
});
