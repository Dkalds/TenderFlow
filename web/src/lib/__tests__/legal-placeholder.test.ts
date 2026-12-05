import { describe, expect, it } from "vitest";
import { esNifValido, esValorLegalPlaceholder } from "../legal-placeholder";

/**
 * El guard que faltaba.
 *
 * `next.config.ts` comprobaba que las variables `NEXT_PUBLIC_LEGAL_*` no
 * estuvieran vacías, y una variable rellena con un recordatorio pasa esa
 * comprobación. En producción se leía, literalmente, «Responsable: PLACEHOLDER
 * LOCAL - NO DESPLEGAR, con NIF X0000000X». Los tres primeros casos de abajo son
 * esos valores exactos: si alguien relaja el predicado, vuelven a publicarse.
 */
describe("esValorLegalPlaceholder", () => {
  it.each([
    ["PLACEHOLDER LOCAL - NO DESPLEGAR", "la razón social que se publicó"],
    ["X0000000X", "el NIF de relleno"],
    ["Domicilio de desarrollo, sin validez legal", "el domicilio de relleno"],
  ])("%s es relleno (%s)", (valor) => {
    expect(esValorLegalPlaceholder(valor)).toBe(true);
  });

  it.each<[string | null | undefined, string]>([
    [undefined, "la variable sin definir"],
    [null, "el valor nulo"],
    ["", "la cadena vacía"],
    ["   ", "sólo espacios"],
  ])("%s cuenta como ausente (%s)", (valor) => {
    expect(esValorLegalPlaceholder(valor)).toBe(true);
  });

  it("caza la marca aunque venga con otra caja o con acentos", () => {
    // Un valor escrito a mano en el panel de Vercel no respeta ninguna
    // convención: normalizar es lo que hace que el guard no dependa de cómo lo
    // tecleó quien lo puso.
    expect(esValorLegalPlaceholder("Dirección De Desarrollo")).toBe(true);
    expect(esValorLegalPlaceholder("PENDIENTE de escritura")).toBe(true);
    expect(esValorLegalPlaceholder("Vía de Ejemplo, 3")).toBe(true);
  });

  it.each([
    ["Tenderflow Analytics, S.L.", "una razón social"],
    ["R9800000J", "un NIF real"],
    ["Paseo de la Castellana 100, 28046 Madrid", "un domicilio real"],
    ["S.L.", "una forma societaria suelta"],
  ])("%s es un dato válido (%s)", (valor) => {
    expect(esValorLegalPlaceholder(valor)).toBe(false);
  });

  // La primera versión comparaba subcadenas y estos cuatro rompían el build de
  // producción por su propia razón social: dentro de «méTODOs» hay un «todo», y
  // «Desarrollos» contiene «desarrollo». Un guard que rechaza a una empresa real
  // es peor que el problema que vino a resolver.
  it.each([
    ["Métodos Avanzados, S.L.", "«todo» dentro de «métodos»"],
    ["Desarrollos Informáticos del Sur, S.A.", "«desarrollo» dentro de «desarrollos»"],
    ["Avenida Todos los Santos 4, 41002 Sevilla", "«todo» dentro de «todos»"],
    ["Consultoría Todoterreno, S.L.", "«todo» dentro de «todoterreno»"],
    ["Ejemplar Servicios Jurídicos, S.L.", "«ejemplo» no está: «ejemplar» sí"],
  ])("%s NO es relleno (%s)", (valor) => {
    expect(esValorLegalPlaceholder(valor)).toBe(false);
  });

  it("sigue cazando la palabra suelta, no sólo la frase", () => {
    expect(esValorLegalPlaceholder("TODO")).toBe(true);
    expect(esValorLegalPlaceholder("Avenida Ejemplo 3")).toBe(true);
    expect(esValorLegalPlaceholder("Pendiente")).toBe(true);
  });

  it("recorta antes de decidir", () => {
    expect(esValorLegalPlaceholder("  Tenderflow Analytics, S.L.  ")).toBe(false);
  });

  it("caza el domicilio que se publicó el 2026-12-02", () => {
    expect(esValorLegalPlaceholder("Domicilio de pruebas")).toBe(true);
  });
});

describe("esNifValido", () => {
  // Los dos primeros son los NIF de relleno que llegaron a producción.
  it.each<[string | undefined, string]>([
    ["X0000000N", "el de 2026-12-02: la letra de X0000000 es la T"],
    ["X0000000X", "el de la primera fuga"],
    ["X0000000T", "acierta la letra, pero el cuerpo es todo ceros"],
    ["00000000T", "DNI a ceros con su letra"],
    ["B00000000", "CIF a ceros con su dígito"],
    ["12345678A", "letra de control equivocada"], // pragma: allowlist secret -- NIF de prueba
    ["B12345675", "dígito de control equivocado"],
    ["", "vacío"],
    [undefined, "sin definir"],
    ["Pendiente", "texto"],
  ])("%s no es un NIF (%s)", (valor) => {
    expect(esNifValido(valor)).toBe(false);
  });

  it.each([
    ["12345678Z", "DNI"],
    ["X1234567L", "NIE"],
    ["B12345674", "CIF con dígito de control"],
    ["b-1234567.4", "con guiones, puntos y minúsculas"],
    ["M1234567L", "persona física con prefijo M"],
    ["ESB12345674", "NIF-IVA con «ES» delante"],
    ["12345678Z​", "con un espacio de ancho cero pegado"],
  ])("%s es un NIF (%s)", (valor) => {
    expect(esNifValido(valor)).toBe(true);
  });
});
