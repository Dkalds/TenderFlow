import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { TenderFlowLogo } from "@/components/layout/tenderflow-logo";
import { MARCA_CUERPO, MARCA_CUNA } from "@/lib/marca";

describe("TenderFlowLogo", () => {
  it("pinta el símbolo de lib/marca, decorativo y sin sombra, con el wordmark y la línea de sector", () => {
    const { container } = render(<TenderFlowLogo />);
    const svg = container.querySelector("svg")!;
    expect(svg).toHaveAttribute("aria-hidden", "true");
    expect(Array.from(svg.querySelectorAll("path"), (p) => p.getAttribute("d"))).toEqual([MARCA_CUERPO, MARCA_CUNA]);
    expect(container.innerHTML).not.toMatch(/shadow/);

    expect(screen.getByText("Outvey")).toHaveClass("font-display");
    // La línea de sector va en frase, sin versal.
    expect(screen.getByText("Sector público").className).not.toMatch(/uppercase|tracking-/);
    // En el HTML del servidor un atributo style lo bloquearía la CSP sin 'unsafe-inline' (C2.8).
    expect(container.querySelector("[style]")).toBeNull();
  });

  it("con showText a false deja solo la marca", () => {
    const { container } = render(<TenderFlowLogo showText={false} />);
    expect(container.querySelector("svg")).toBeInTheDocument();
    expect(container.textContent).toBe("");
  });

  it("el símbolo mide lo que dice boxSize", () => {
    const { container } = render(<TenderFlowLogo boxSize={26} />);
    expect(container.querySelector("svg")).toHaveClass("size-[26px]");
  });
});
