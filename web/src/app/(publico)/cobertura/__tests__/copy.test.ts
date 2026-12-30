import { describe, expect, it } from "vitest";
import { esValorLegalPlaceholder } from "@/lib/legal-placeholder";
import * as copy from "../_lib/copy";

/**
 * Un «por completar» publicado en `/cobertura` no rompe nada y desmiente lo que
 * la página existe para afirmar. Se recorre el módulo por reflexión: una frase
 * nueva entra en el test por existir. El texto que llega por la API lo vigila
 * `tests/test_t7_cobertura.py`.
 */
function cadenas(valor: unknown, ruta: string): [string, string][] {
  if (typeof valor === "string") return [[ruta, valor]];
  if (!valor || typeof valor !== "object") return [];
  return Object.entries(valor).flatMap(([k, v]) => cadenas(v, `${ruta}.${k}`));
}

const TEXTOS = cadenas(copy, "copy");

describe("el copy de /cobertura", () => {
  it("encuentra texto que revisar", () => {
    expect(TEXTOS.length).toBeGreaterThanOrEqual(20);
  });

  // Sin porcentajes: los feeds regionales no se suman como censo (`docs/regional-source-coverage.md`).
  it.each(TEXTOS)("%s no es un relleno de desarrollo ni publica un porcentaje", (_ruta, texto) => {
    expect(esValorLegalPlaceholder(texto)).toBe(false);
    expect(texto).not.toMatch(/\d+([.,]\d+)?\s*%/);
  });

  it("declara explícitamente que no hay cuota de mercado", () => {
    expect(copy.FUENTES.sinCuota.toLowerCase()).toContain("cuota de mercado");
  });
});
