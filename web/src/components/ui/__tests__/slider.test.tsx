import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { Slider } from "@/components/ui/slider";

describe("Slider", () => {
  it("el nombre, el valor y los límites van en el thumb, el único control que ve el lector", () => {
    const { container } = render(
      <Slider aria-label="Peso de Importe" defaultValue={[30]} min={5} max={200} className="propia" disabled />,
    );
    const thumb = screen.getByRole("slider", { name: "Peso de Importe" });
    expect(thumb).toHaveAttribute("aria-valuenow", "30");
    expect(thumb).toHaveAttribute("aria-valuemin", "5");
    expect(thumb).toHaveAttribute("aria-valuemax", "200");
    expect(container.firstChild).not.toHaveAttribute("aria-label");
    expect(container.firstChild).toHaveClass("propia");
    expect(container.firstChild).toHaveAttribute("data-disabled");
  });

  it("forwards aria-labelledby to the thumb", () => {
    render(
      <>
        <span id="rotulo">Rollout</span>
        <Slider aria-labelledby="rotulo" defaultValue={[20]} max={100} />
      </>,
    );
    expect(screen.getByRole("slider", { name: "Rollout" })).toBeInTheDocument();
  });
});
