/**
 * `ChipBanda` y `CotaScore`: la puntuación pintada como profundidad, sobre los
 * tokens `--cota-*`. El contraste de cada par lo mide `contraste-tokens.test.ts`.
 */
import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { ChipBanda, CotaScore, esBandaConocida } from "@/components/console/chip-banda";

const BANDAS = [
  ["Caliente", "hot"],
  ["Atractiva", "warm"],
  ["Tibia", "cold"],
  ["Descarte", "skip"],
] as const;

describe("ChipBanda", () => {
  it.each(BANDAS)("%s se pinta con su cota (%s), sin estilo inline", (banda, cota) => {
    render(<ChipBanda banda={banda} />);
    const chip = screen.getByText(banda);
    expect(chip.tagName).toBe("SPAN");
    expect(chip).toHaveAttribute("data-slot", "chip-banda");
    expect(chip).toHaveClass(`bg-cota-${cota}`, `text-cota-${cota}-foreground`);
    expect(chip).not.toHaveAttribute("style");
  });

  it("sin banda dice «Sin puntuar» con el color de descarte", () => {
    render(<ChipBanda banda={null} />);
    expect(screen.getByText("Sin puntuar")).toHaveClass("bg-cota-skip");
  });

  it("una banda que no conoce se pinta tal cual, con el color neutro de descarte", () => {
    render(<ChipBanda banda="Otra" />);
    expect(screen.getByText("Otra")).toHaveClass("bg-cota-skip");
  });

  it("no es la semántica de error: «Caliente» no usa destructive", () => {
    render(<ChipBanda banda="Caliente" />);
    expect(screen.getByText("Caliente").className).not.toMatch(/destructive/);
  });

  it("reenvía atributos (aria-label, className) y admite la talla md", () => {
    render(<ChipBanda banda="Tibia" size="md" aria-label="Puntuación: Tibia" className="ml-2" />);
    const chip = screen.getByLabelText("Puntuación: Tibia");
    expect(chip).toHaveClass("ml-2", "text-tf-meta");
  });

  it("la talla por defecto es la de filas: 11 px", () => {
    render(<ChipBanda banda="Tibia" />);
    expect(screen.getByText("Tibia")).toHaveClass("h-5", "text-tf-micro");
  });
});

describe("CotaScore", () => {
  it("la cifra redondeada, en la cota de su banda", () => {
    render(<CotaScore score={87.4} banda="Caliente" />);
    expect(screen.getByText("87")).toHaveClass("bg-cota-hot", "font-display");
  });

  it("sin puntuación pinta la raya, no un cero", () => {
    render(<CotaScore score={null} banda={null} />);
    expect(screen.getByText("—")).toHaveClass("bg-cota-skip");
  });
});

describe("esBandaConocida", () => {
  it("reconoce las cuatro bandas de la API y nada más", () => {
    for (const [banda] of BANDAS) expect(esBandaConocida(banda)).toBe(true);
    expect(esBandaConocida("caliente")).toBe(false);
    expect(esBandaConocida("toString")).toBe(false);
    expect(esBandaConocida(null)).toBe(false);
    expect(esBandaConocida(undefined)).toBe(false);
  });
});
