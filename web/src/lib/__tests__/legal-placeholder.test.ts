import { describe, expect, it } from "vitest";
import { esNifValido, esValorLegalPlaceholder } from "../legal-placeholder";

describe("esValorLegalPlaceholder", () => {
  it.each<[string | null | undefined, string]>([
    // Los cuatro valores que llegaron a publicarse.
    ["PLACEHOLDER LOCAL - NO DESPLEGAR", "razón social"],
    ["X0000000X", "NIF"],
    ["Domicilio de desarrollo, sin validez legal", "domicilio"],
    ["Domicilio de pruebas", "domicilio"],
    [undefined, "la variable sin definir"],
    [null, "el valor nulo"],
    ["", "la cadena vacía"],
    ["   ", "sólo espacios"],
    ["Dirección De Desarrollo", "otra caja y acentos"],
    ["PENDIENTE de escritura", "otra caja"],
    ["Vía de Ejemplo, 3", "acentos"],
    ["TODO", "la palabra suelta"],
    ["Avenida Ejemplo 3", "la palabra suelta"],
    ["Pendiente", "la palabra suelta"],
  ])("%s es relleno (%s)", (valor) => {
    expect(esValorLegalPlaceholder(valor)).toBe(true);
  });

  it.each([
    ["Tenderflow Analytics, S.L.", "una razón social"],
    ["  Tenderflow Analytics, S.L.  ", "con espacios alrededor"],
    ["R9800000J", "un NIF real"],
    ["Paseo de la Castellana 100, 28046 Madrid", "un domicilio real"],
    ["S.L.", "una forma societaria suelta"],
    // La marca se busca por palabras: por subcadenas, estas empresas reales
    // romperían el build de producción.
    ["Métodos Avanzados, S.L.", "«todo» dentro de «métodos»"],
    ["Desarrollos Informáticos del Sur, S.A.", "«desarrollo» dentro de «desarrollos»"],
    ["Avenida Todos los Santos 4, 41002 Sevilla", "«todo» dentro de «todos»"],
    ["Consultoría Todoterreno, S.L.", "«todo» dentro de «todoterreno»"],
    ["Ejemplar Servicios Jurídicos, S.L.", "«ejemplo» no está: «ejemplar» sí"],
  ])("%s es un dato válido (%s)", (valor) => {
    expect(esValorLegalPlaceholder(valor)).toBe(false);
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
