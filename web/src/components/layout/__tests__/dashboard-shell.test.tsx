import { describe, it, expect, afterEach, vi } from "vitest";
import { act, render, screen } from "@testing-library/react";

const { ruta } = vi.hoisted(() => ({ ruta: { actual: "/radar" } }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
  usePathname: () => ruta.actual,
}));

import { DashboardShell } from "@/components/layout/dashboard-shell";
import { LiveRegion } from "@/components/live-region";
import { useDensity } from "@/lib/density";

afterEach(() => {
  act(() => useDensity.setState({ compact: false }));
  ruta.actual = "/radar";
});

describe("DashboardShell", () => {
  it("`main` es el destino del salto de contenido y la caja con scroll del marco", () => {
    render(<DashboardShell>contenido</DashboardShell>);
    const main = screen.getByRole("main");

    expect(main).toHaveAttribute("id", "main-content");
    // Sin él el salto mueve el scroll pero no el foco en Safari.
    expect(main).toHaveAttribute("tabindex", "-1");
    // `relative`: un `sr-only` sin ancestro posicionado colgaría del viewport y alargaría el documento.
    expect(main).toHaveClass("relative", "min-h-0", "flex-1", "overflow-auto");
    // El borde de scroll solo mide lo que debe si el centinela es el primer hijo de quien scrollea.
    expect(main.firstElementChild).toHaveAttribute("data-scroll-edge-sentinel");
  });

  it("declara la densidad para que la hoja de estilos actúe sobre las primitivas", () => {
    render(<DashboardShell>contenido</DashboardShell>);
    expect(screen.getByRole("main")).toHaveAttribute("data-density", "normal");

    act(() => useDensity.setState({ compact: true }));
    expect(screen.getByRole("main")).toHaveAttribute("data-density", "compact");
  });

  it("al cambiar de pantalla anuncia el espacio nuevo y lleva el foco al contenido; al entrar o repintar, no", () => {
    const pantalla = (contenido: string) => (
      <>
        <DashboardShell>{contenido}</DashboardShell>
        <LiveRegion />
      </>
    );
    const { container, rerender } = render(pantalla("uno"));
    const anuncio = container.querySelector("[aria-live]");
    expect(anuncio).toHaveTextContent(/^$/);
    rerender(pantalla("dos"));
    expect(anuncio).toHaveTextContent(/^$/);

    ruta.actual = "/mercado";
    rerender(pantalla("tres"));
    expect(anuncio).toHaveTextContent(/^Mercado$/);
    expect(screen.getByRole("main")).toHaveFocus();
  });
});
