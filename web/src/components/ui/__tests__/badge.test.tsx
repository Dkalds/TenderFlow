import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { Badge, type BadgeProps } from "@/components/ui/badge";

function chapa(props: BadgeProps = {}) {
  render(<Badge {...props}>Activo</Badge>);
  return screen.getByText("Activo");
}

describe("Badge", () => {
  it("es un span: puede ir dentro de un párrafo", () => {
    expect(chapa().nodeName).toBe("SPAN");
  });

  it("no finge ser interactivo: sin hover, foco, transición ni sombra", () => {
    expect(chapa().className).not.toMatch(/hover:|focus:|transition|shadow/);
  });

  it("por defecto es neutral, no el primario macizo de shadcn", () => {
    const { className } = chapa();
    expect(className).toContain("bg-muted-foreground/10");
    expect(className).not.toContain("bg-primary ");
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
    expect(chapa({ variant })).toHaveClass(clases);
  });

  it("la talla sm baja a 12 px y respeta la clase del llamador", () => {
    expect(chapa({ size: "sm", className: "propia" })).toHaveClass("text-tf-micro", "h-5", "propia");
  });
});
