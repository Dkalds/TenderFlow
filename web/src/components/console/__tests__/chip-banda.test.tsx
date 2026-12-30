/**
 * `ChipBanda`: la banda de puntuación sobre los tokens `--score-*`, y el
 * contraste que promete su comentario (texto sobre su tinte al 10 % encima de la
 * tarjeta, en los dos temas).
 */
import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { ChipBanda, esBandaConocida } from "@/components/console/chip-banda";
import { color, mezcla, ratioContraste } from "@/test/contraste";

const BANDAS = [
  ["Caliente", "score-hot"],
  ["Atractiva", "score-warm"],
  ["Tibia", "score-cold"],
  ["Descarte", "score-skip"],
] as const;

describe("ChipBanda", () => {
  it.each(BANDAS)("%s se pinta con su token (--%s), sin estilo inline y en la talla de filas", (banda, token) => {
    render(<ChipBanda banda={banda} />);
    const chip = screen.getByText(banda);
    expect(chip.tagName).toBe("SPAN");
    expect(chip).toHaveAttribute("data-slot", "chip-banda");
    expect(chip).toHaveClass(
      `text-[hsl(var(--${token}))]`,
      `bg-[hsl(var(--${token})/0.1)]`,
      `border-[hsl(var(--${token})/0.3)]`,
      "h-5",
      "text-tf-micro",
    );
    // Ni es la semántica de error ni pierde el relleno en oscuro.
    expect(chip.className).not.toMatch(/destructive|dark:bg-transparent/);
    expect(chip).not.toHaveAttribute("style");
  });

  it.each([
    ["sin banda dice «Sin puntuar»", null, "Sin puntuar"],
    ["una banda que no conoce se pinta tal cual", "Otra", "Otra"],
  ])("%s, con el color neutro de descarte", (_caso, banda, texto) => {
    render(<ChipBanda banda={banda} />);
    expect(screen.getByText(texto).className).toContain("--score-skip");
  });

  it("reenvía atributos (aria-label, className) y admite la talla md", () => {
    render(<ChipBanda banda="Tibia" size="md" aria-label="Puntuación: Tibia" className="ml-2" />);
    expect(screen.getByLabelText("Puntuación: Tibia")).toHaveClass("ml-2", "text-tf-meta");
  });
});

describe("esBandaConocida", () => {
  it("reconoce las cuatro bandas de la API y nada más", () => {
    for (const [banda] of BANDAS) expect(esBandaConocida(banda)).toBe(true);
    for (const otra of ["caliente", "toString", null, undefined]) expect(esBandaConocida(otra)).toBe(false);
  });
});

describe.each(["claro", "oscuro"] as const)("contraste del chip sobre la tarjeta (4,5:1) en %s", (tema) => {
  it.each(BANDAS)("%s sobre su tinte al 10 %%", (_banda, token) => {
    const texto = color(tema, token);
    expect(ratioContraste(texto, mezcla(texto, color(tema, "card"), 0.1))).toBeGreaterThanOrEqual(4.5);
  });
});
