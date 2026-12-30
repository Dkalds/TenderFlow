import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { Badge } from "@/components/ui/badge";

describe("Badge", () => {
  it("renders children text", () => {
    render(<Badge>Activo</Badge>);
    expect(screen.getByText("Activo")).toBeInTheDocument();
  });

  it.each([
    // Los tonos son un tinte al 10 % con el borde al 30 % y el texto del tono.
    ["success", "bg-success/10 text-success border-success/30"],
    ["warning", "bg-warning/10 text-warning border-warning/30"],
    ["info", "bg-info/10 text-info border-info/30"],
    // Sin relleno en oscuro: sobre su propio tinte no llega a 4,5:1.
    ["destructive", "bg-destructive/10 text-destructive border-destructive/30 dark:bg-transparent"],
    ["secondary", "bg-secondary text-secondary-foreground border-transparent"],
    ["outline", "border-border text-foreground"],
    ["default", "bg-primary-selected text-primary border-primary-line"],
  ] as const)("la variante %s lleva sus colores: %s", (variant, clases) => {
    render(<Badge variant={variant}>x</Badge>);
    expect(screen.getByText("x")).toHaveClass(clases);
  });

  it("applies custom className", () => {
    const { container } = render(<Badge className="custom-class">x</Badge>);
    expect(container.firstChild).toHaveClass("custom-class");
  });

  it("es un span: puede ir dentro de un párrafo", () => {
    // Un `div` dentro de un `<p>` es HTML inválido y React avisa al hidratar.
    const { container } = render(<Badge>test</Badge>);
    expect(container.firstChild?.nodeName).toBe("SPAN");
  });

  it("no finge ser interactivo: sin hover, foco, transición ni sombra", () => {
    const { container } = render(<Badge>x</Badge>);
    const clases = (container.firstChild as HTMLElement).className;
    expect(clases).not.toMatch(/hover:|focus:|transition|shadow/);
  });

  it("por defecto es neutral, no el primario macizo de shadcn", () => {
    const { container } = render(<Badge>x</Badge>);
    const clases = (container.firstChild as HTMLElement).className;
    expect(clases).toContain("bg-muted-foreground/10");
    expect(clases).not.toContain("bg-primary ");
  });

  it("la talla sm baja a 12 px", () => {
    const { container } = render(<Badge size="sm">x</Badge>);
    expect(container.firstChild).toHaveClass("text-tf-micro", "h-5");
  });
});
