import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { StatusBadge } from "@/components/ui/status-badge";

it.each([null, undefined, ""])("StatusBadge sin valor (%s) pinta un guion", (value) => {
  const { container } = render(<StatusBadge value={value} />);
  expect(container.textContent).toBe("-");
});

describe("StatusBadge — estado", () => {
  // Llega la etiqueta o el código de la columna; se lee siempre la etiqueta.
  it.each([
    ["Publicada", "Publicada"],
    ["Adjudicada", "Adjudicada"],
    ["Resuelta", "Resuelta"],
    ["Desierta", "Desierta"],
    ["Anulada", "Anulada"],
    ["En plazo", "En plazo"],
    ["PUB", "Publicada"],
    ["AGR", "Publicación agregada"],
    ["ADJ", "Adjudicada"],
    // Uno que no se conoce sale tal cual.
    ["FASE NUEVA", "FASE NUEVA"],
  ])("%s se lee y se anuncia «%s»", (value, etiqueta) => {
    render(<StatusBadge value={value} />);
    expect(screen.getByText(etiqueta)).toHaveAttribute("aria-label", `Estado: ${etiqueta}`);
  });

  it("es un Badge (span) del tono del estado, con un punto; con showIcon, su icono", () => {
    const { container, rerender } = render(<StatusBadge value="ADJ" className="propia" />);
    expect(container.firstChild?.nodeName).toBe("SPAN");
    expect(container.firstChild).toHaveClass("text-success", "propia");
    expect(container.querySelector("svg")).toBeNull();
    expect(container.querySelector("[aria-hidden=true]")).toBeInTheDocument();
    rerender(<StatusBadge value="ADJ" showIcon />);
    expect(container.querySelector("svg")).toBeInTheDocument();
  });
});

describe("StatusBadge — banda", () => {
  it.each(["Caliente", "Atractiva", "Tibia", "Descarte"])(
    "%s delega en ChipBanda, sin iconos del tiempo ni con showIcon",
    (value) => {
      const { container } = render(<StatusBadge value={value} kind="band" showIcon />);
      expect(screen.getByLabelText(`Puntuación: ${value}`)).toHaveAttribute("data-slot", "chip-banda");
      expect(screen.getByText(value)).toBeInTheDocument();
      expect(container.querySelector("svg")).toBeNull();
    },
  );

  it("una banda alta va sobre los tokens de puntuación: no es un error", () => {
    render(<StatusBadge value="Caliente" kind="band" />);
    const { className } = screen.getByLabelText("Puntuación: Caliente");
    expect(className).toContain("bg-cota-hot");
    expect(className).not.toMatch(/destructive/);
  });
});
