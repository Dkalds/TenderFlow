import { describe, expect, it } from "vitest";
import { importeDicho } from "../frase-cifras";

describe("importeDicho", () => {
  it.each([
    ["450.000", 450_000],
    ["1.234.567,89 €", 1_234_567.89],
    ["100 mil", 100_000],
    ["100k €", 100_000],
    ["1,5M", 1_500_000],
    ["1 millón", 1_000_000],
    ["1,1 millones de euros", 1_100_000],
    ["2 M€", 2_000_000],
    ["1.500 millones", 1_500_000_000],
    // A medio escribir: la coma todavía no lleva decimales.
    ["450,", 450],
    ["0", 0],
  ])("lee %j como %d", (texto, importe) => {
    expect(importeDicho(texto)).toBe(importe);
  });

  it.each(["", "€", "mucho", "mil", "-5 mil", "1.23.456", "5 kg", "100 mil más"])("no lee %j", (texto) => {
    expect(importeDicho(texto)).toBeNull();
  });
});
