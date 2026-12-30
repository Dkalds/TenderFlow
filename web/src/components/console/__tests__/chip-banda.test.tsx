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
  it.each(BANDAS)("%s se pinta con su cota (%s), sin estilo inline y en la talla de filas", (banda, cota) => {
    render(<ChipBanda banda={banda} />);
    const chip = screen.getByText(banda);
    expect(chip.tagName).toBe("SPAN");
    expect(chip).toHaveAttribute("data-slot", "chip-banda");
    expect(chip).toHaveClass(`bg-cota-${cota}`, `text-cota-${cota}-foreground`, "h-5", "text-tf-micro");
    // No es la semántica de error.
    expect(chip.className).not.toMatch(/destructive/);
    expect(chip).not.toHaveAttribute("style");
  });

  it.each([
    ["sin banda dice «Sin puntuar»", null, "Sin puntuar"],
    ["una banda que no conoce se pinta tal cual", "Otra", "Otra"],
  ])("%s, con el color neutro de descarte", (_caso, banda, texto) => {
    render(<ChipBanda banda={banda} />);
    expect(screen.getByText(texto)).toHaveClass("bg-cota-skip");
  });

  it("reenvía atributos (aria-label, className) y admite la talla md", () => {
    render(<ChipBanda banda="Tibia" size="md" aria-label="Puntuación: Tibia" className="ml-2" />);
    expect(screen.getByLabelText("Puntuación: Tibia")).toHaveClass("ml-2", "text-tf-meta");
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
    for (const otra of ["caliente", "toString", null, undefined]) expect(esBandaConocida(otra)).toBe(false);
  });
});
