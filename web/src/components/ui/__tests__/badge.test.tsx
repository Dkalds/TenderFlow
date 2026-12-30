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

  it("los tonos son un tinte al 10 % con el texto del tono", () => {
    expect(chapa({ variant: "warning" })).toHaveClass("bg-warning/10", "text-warning", "border-warning/30");
  });

  it("la talla sm baja a 11 px y respeta la clase del llamador", () => {
    expect(chapa({ size: "sm", className: "propia" })).toHaveClass("text-tf-micro", "h-5", "propia");
  });
});
