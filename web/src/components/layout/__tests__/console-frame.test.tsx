/**
 * El marco del dashboard (`components/layout/console-frame.tsx`): qué bandas de
 * cromo monta y dónde. jsdom no calcula cajas, así que se fija el contrato de
 * clases; la medida real la cubre `e2e/responsive.spec.ts`.
 */
import { describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { irA } from "@/test/navegacion-superficial";
import { ConsoleFrame } from "@/components/layout/console-frame";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));
// El rail, como el real, devuelve dos hermanos: el de escritorio y la barra superior móvil.
vi.mock("@/components/layout/console-rail", () => ({
  ConsoleRail: () => (
    <>
      <nav data-testid="rail" />
      <div data-testid="barra-movil" />
    </>
  ),
}));
vi.mock("@/components/layout/barra-inferior", () => ({
  BarraInferior: () => <nav data-testid="barra-inferior" />,
}));
vi.mock("@/components/layout/scope-bar", () => ({
  ScopeBar: () => <div data-testid="scope-bar" />,
}));
vi.mock("@/components/layout/dashboard-shell", () => ({
  DashboardShell: ({ children }: { children: React.ReactNode }) => <main data-testid="shell">{children}</main>,
}));

describe("ConsoleFrame", () => {
  const montar = () => {
    render(
      <ConsoleFrame lateral={<aside data-testid="lateral" />}>
        <p>contenido</p>
      </ConsoleFrame>,
    );
    return {
      marco: screen.getByTestId("barra-movil").parentElement!,
      columna: screen.getByTestId("shell").parentElement!,
    };
  };

  it("monta rail, barra de ámbito y shell con el contenido", () => {
    montar();
    expect(screen.getByTestId("rail")).toBeInTheDocument();
    expect(screen.getByTestId("scope-bar")).toBeInTheDocument();
    expect(screen.getByTestId("shell")).toContainElement(screen.getByText("contenido"));
  });

  it.each([
    ["/detalle", false],
    ["/detalle?ccaa=Madrid&lic=ES-1", false],
    ["/detalle?historico=1", true],
    ["/detalle?estado=ADJ", true],
    ["/radar", true],
  ])("en %s, ¿barra de ámbito? %s: lo que está en plazo trae sus propios filtros", (ruta, conBarra) => {
    irA(ruta);
    montar();
    expect(screen.queryByTestId("scope-bar") !== null).toBe(conBarra);
    irA("/");
  });

  it("en móvil apila: la barra superior encima de la columna y la inferior debajo, en el flujo", () => {
    const { marco, columna } = montar();
    const inferior = screen.getByTestId("barra-inferior");

    expect(columna.parentElement).toBe(marco);
    expect(marco).toHaveClass("flex", "flex-col", "md:flex-row");
    expect(marco).not.toHaveClass("flex-row");
    // En flujo y no `fixed`: el final de una pantalla nunca queda tapado por la barra.
    expect(inferior.parentElement).toBe(marco);
    expect(columna.compareDocumentPosition(inferior) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("la ranura lateral es una columna hermana de la pantalla: la desplaza, no la tapa", () => {
    const { marco, columna } = montar();
    expect(screen.getByTestId("lateral").parentElement).toBe(marco);
    expect(columna).toHaveClass("min-w-0", "flex-1");
  });

  it("el marco mide la pantalla y la columna encoge, para que se desplace `#main-content` y no el documento", () => {
    const { marco, columna } = montar();
    // `dvh`: en iOS Safari `100vh` no descuenta la barra de direcciones.
    expect(marco).toHaveClass("h-dvh");
    expect(marco).not.toHaveClass("h-screen");
    expect(columna).toHaveClass("flex", "flex-col", "flex-1", "min-h-0");
    for (const caja of [marco, columna]) expect(caja.className).not.toContain("min-h-screen");
  });
});
