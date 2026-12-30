import { describe, expect, it } from "vitest";
import { safeRedirectPath } from "../safe-redirect";

describe("safeRedirectPath", () => {
  it.each([
    ["una ruta interna", "/licitaciones?estado=abierta#results"],
    ["una ruta de 2.048 caracteres, el límite incluido", `/${"a".repeat(2_047)}`],
  ])("conserva %s", (_caso, ruta) => {
    expect(safeRedirectPath(ruta)).toBe(ruta);
  });

  it.each([
    ["una URL externa", "https://evil.example"],
    ["una doble barra", "//evil.example"],
    ["una barra invertida", "/\\evil.example"],
    ["un esquema ejecutable", "javascript:alert(1)"],
    ["la ausencia de destino", null],
    ["2.049 caracteres", `/${"a".repeat(2_048)}`],
    // Se resolvería a una ruta interna, pero no la que nadie escribió.
    ["una ruta relativa, sin la barra inicial", "detalle?lic=1"],
    // Pasaría la comprobación de origen: es el host ficticio contra el que se resuelve.
    ["una doble barra hacia el host de referencia", "//tenderflow.invalid/detalle"],
    // El parser de URLs descarta estos tres caracteres y deja la doble barra.
    ["un tabulador entre las dos barras", "/\t/evil.example"],
    ["un salto de línea entre las dos barras", "/\n/evil.example"],
    ["un retorno de carro entre las dos barras", "/\r/evil.example/entrar"],
  ])("rechaza %s", (_caso, candidata) => {
    expect(safeRedirectPath(candidata)).toBe("/resumen");
  });
});
