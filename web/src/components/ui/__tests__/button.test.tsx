import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { Button, type ButtonProps } from "@/components/ui/button";

function boton(props: ButtonProps = {}) {
  render(<Button {...props}>Guardar</Button>);
  return screen.getByRole("button", { name: "Guardar" });
}

describe("Button", () => {
  it.each([
    [false, 1],
    [true, 0],
  ])("con disabled=%s, un clic llega %i veces", (disabled, veces) => {
    const onClick = vi.fn();
    const ref = { current: null as HTMLButtonElement | null };
    fireEvent.click(boton({ disabled, onClick, ref, className: "propia" }));
    expect(onClick).toHaveBeenCalledTimes(veces);
    expect(ref.current).toBe(screen.getByRole("button"));
    expect(ref.current).toHaveClass("propia");
  });

  it("asChild renders the button styling onto the child element, not a wrapping <button>", () => {
    render(
      <Button asChild>
        <a href="/somewhere">go</a>
      </Button>,
    );
    expect(screen.getByRole("link", { name: "go" })).toHaveClass("inline-flex");
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("sm: 28 px desde md (32 en móvil), 12 px de letra e iconos a 14 px", () => {
    const sm = boton({ size: "sm" });
    expect(sm).toHaveClass("h-8", "md:h-7", "text-tf-meta", "[&_svg]:size-3.5");
    // La talla pisa de verdad el tamaño base (pasa por cn()).
    expect(sm).not.toHaveClass("text-sm");
  });

  it("icon-sm es el botón de solo icono de la consola", () => {
    expect(boton({ size: "icon-sm" })).toHaveClass("size-8", "md:size-7");
  });

  it.each(["default", "destructive", "outline", "secondary", "ghost", "link"] as const)(
    "%s es plano: sin la sombra de shadcn",
    (variant) => {
      expect(boton({ variant }).className).not.toMatch(/(^|\s)shadow/);
    },
  );

  it("la pulsación anima `scale` (la propiedad que escribe Tailwind 4)", () => {
    const { className } = boton();
    expect(className).toContain("active:scale-[0.97]");
    expect(className).toContain("scale]");
    expect(className).toContain("motion-reduce:active:scale-100");
  });
});
