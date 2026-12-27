/**
 * Los importes en euros se leen como se escriben aquí: el punto separa miles.
 * Con `numeroDeTexto` a secas, «450.000» se guardaba como 450 €.
 */
import * as z from "zod/mini";
import { describe, expect, it } from "vitest";
import { importeDeTexto, importeOpcional, numeroDeTexto, textoDeImporte } from "@/lib/forms/valores";

describe("importeDeTexto", () => {
  it.each([
    ["450.000", 450000],
    ["1.234.567,89", 1234567.89],
    ["450000,50", 450000.5],
    ["450000.5", 450000.5],
    ["12.50", 12.5],
    ["0.123", 0.123],
    ["450.000 €", 450000],
    ["170000", 170000],
    ["0", 0],
  ])("lee %j como %d", (texto, importe) => {
    expect(importeDeTexto(texto)).toBe(importe);
  });

  it.each(["", "   ", "€", "abc", "-5", "1.23.456"])("no lee %j", (texto) => {
    expect(importeDeTexto(texto)).toBeNull();
  });
});

describe("textoDeImporte", () => {
  // «450.125» son 450 € con 125 milésimas en la base y 450125 € al releerlo:
  // lo guardado se escribe con coma para que abrir y guardar no lo cambie.
  it.each([0, 1000, 450000, 450000.5, 450.125, 1234567.89])("ida y vuelta de %d", (importe) => {
    expect(importeDeTexto(textoDeImporte(importe))).toBe(importe);
  });

  it("sin importe, vacío", () => {
    expect(textoDeImporte(null)).toBe("");
    expect(textoDeImporte(undefined)).toBe("");
  });
});

describe("importeOpcional", () => {
  it("acepta los miles con punto y el campo vacío, y rechaza lo que no se entiende", () => {
    const valido = (texto: string) => z.safeParse(importeOpcional, texto).success;
    expect(["", "450.000", "1.234.567,89 €"].map(valido)).toEqual([true, true, true]);
    expect(["abc", "-5", "1.23.456"].map(valido)).toEqual([false, false, false]);
  });
});

describe("numeroDeTexto", () => {
  // Sirve a porcentajes, pesos y probabilidades: ahí «12.500» sí es doce y medio.
  it("sigue leyendo el punto como decimal", () => {
    expect(numeroDeTexto("12.500")).toBe(12.5);
  });
});
