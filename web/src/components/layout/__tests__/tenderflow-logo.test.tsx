import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { TenderFlowLogo } from "@/components/layout/tenderflow-logo";
import { TF_MARK_PATHS } from "@/lib/marca";

describe("TenderFlowLogo", () => {
  it("pinta el trazo de lib/marca, decorativo y sin sombra, con el wordmark y la línea de sector", () => {
    const { container } = render(<TenderFlowLogo />);
    const svg = container.querySelector("svg")!;
    expect(svg).toHaveAttribute("aria-hidden", "true");
    expect(Array.from(svg.querySelectorAll("path"), (p) => p.getAttribute("d"))).toEqual([...TF_MARK_PATHS]);
    expect(svg.parentElement!.className).not.toMatch(/shadow/);

    expect(screen.getByText("TenderFlow")).toHaveClass("font-display");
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

  it("el icono escala con boxSize", () => {
    const { container } = render(<TenderFlowLogo boxSize={26} />);
    const svg = container.querySelector("svg");
    // round(26 * 0.58) = 15
    expect(svg).toHaveAttribute("width", "15");
    expect(svg).toHaveAttribute("height", "15");
    expect(svg?.parentElement).toHaveClass("size-[26px]", "rounded-md");
  });
});
