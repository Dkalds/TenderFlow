import { describe, expect, it } from "vitest";
import { conPalabras, leerIntereses, sinPalabras, sugerirCpvs } from "../intereses";

const CATALOGO = [
  { codigo: "72000000", nombre: "Servicios TI: consultoría, desarrollo, internet" },
  { codigo: "72267100", nombre: "Mantenimiento de software" },
  { codigo: "48000000", nombre: "Paquetes de software" },
];

describe("leerIntereses", () => {
  it("separa lo pegado en palabras y CPV, sin el dígito de control", () => {
    expect(leerIntereses("SAP, 72267100-0; abap\nservicios de apoyo, 7226")).toEqual({
      palabras: ["SAP", "abap", "servicios de apoyo"],
      cpvs: ["72267100", "7226"],
    });
  });

  it("no repite, y un número que no es un CPV es una palabra", () => {
    expect(leerIntereses("sap, SAP, 365, 2026-2027")).toEqual({ palabras: ["sap", "365", "2026-2027"], cpvs: [] });
    expect(leerIntereses(" , ;\n")).toEqual({ palabras: [], cpvs: [] });
  });
});

describe("añadir y quitar", () => {
  it("la misma palabra con otra tilde u otra mayúscula es la misma", () => {
    expect(conPalabras(["gestión"], ["GESTION", "nómina"])).toEqual(["gestión", "nómina"]);
    expect(sinPalabras(["gestión", "nómina"], ["Gestion"])).toEqual(["nómina"]);
  });
});

describe("sugerirCpvs", () => {
  it("casa por nombre o por el principio del código, sin los ya puestos", () => {
    const codigos = (texto: string, puestos: string[] = []) =>
      sugerirCpvs(texto, CATALOGO, puestos).map(({ codigo }) => codigo);
    expect(codigos("SOFTWARE")).toEqual(["72267100", "48000000"]);
    expect(codigos("consultoria")).toEqual(["72000000"]);
    expect(codigos("7226")).toEqual(["72267100"]);
    expect(codigos("software", ["48000000"])).toEqual(["72267100"]);
    // Con dos letras saldría medio catálogo.
    expect(codigos("so")).toEqual([]);
  });
});
