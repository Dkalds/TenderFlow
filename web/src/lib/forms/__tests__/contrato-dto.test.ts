import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import * as z from "zod/mini";
import { esquemaDeDto } from "../dto-schema";
import { CONTRATOS_DE_FORMULARIO } from "../esquemas";

/**
 * Deriva entre los esquemas de formulario y el OpenAPI generado.
 *
 * `src/generated/api.d.ts` se lee como texto: un tipo no existe en tiempo de
 * ejecución, y así el test lo dice aunque nadie haya recompilado el formulario.
 */
const LINEAS = readFileSync(path.resolve(__dirname, "../../../generated/api.d.ts"), "utf8").split(/\r?\n/);

/** Campos de primer nivel de `components["schemas"][nombre]`. */
function camposDelDto(nombre: string) {
  const inicio = LINEAS.indexOf(`        ${nombre}: {`);
  if (inicio < 0) throw new Error(`El DTO ${nombre} no está en api.d.ts`);
  const campos: { clave: string; obligatoria: boolean; conDefault: boolean }[] = [];
  let bloque = "";
  for (const linea of LINEAS.slice(inicio + 1)) {
    if (/^ {8}\}/.test(linea)) break;
    // Doce espacios: primer nivel. Los objetos anidados (`weights`) van más
    // adentro y sus claves no son del DTO.
    const campo = /^ {12}"?([\w-]+)"?(\?)?:/.exec(linea);
    if (campo) campos.push({ clave: campo[1], obligatoria: !campo[2], conDefault: bloque.includes("@default") });
    // Cada campo o comentario nuevo de primer nivel empieza un bloque limpio.
    if (campo || /^ {12}\/\*\*/.test(linea)) bloque = "";
    bloque += linea;
  }
  return campos;
}

describe("esquemas de formulario frente al DTO generado", () => {
  it("el lector de api.d.ts encuentra claves y distingue las obligatorias", () => {
    expect(camposDelDto("LoginRequest").map(({ clave, obligatoria }) => [clave, obligatoria])).toEqual([
      ["email", true],
      ["password", true],
      ["remember", true],
    ]);
    // `weights` es un objeto anidado: sus claves no deben colarse.
    expect(camposDelDto("UserProfileBody").map(({ clave }) => clave)).not.toContain("key");
    expect(() => camposDelDto("NoExiste")).toThrow(/NoExiste/);
  });

  describe.each(Object.entries(CONTRATOS_DE_FORMULARIO))("%s", (_formulario, contrato) => {
    const campos = camposDelDto(contrato.dto);

    it("cada clave del DTO está validada u omitida a sabiendas, solo una de las dos, y no hay ajenas", () => {
      const decididas = [...contrato.claves, ...contrato.omitidas].sort();
      expect(decididas).toEqual(campos.map(({ clave }) => clave).sort());
    });

    it("no omite ninguna clave obligatoria sin default", () => {
      // openapi-typescript marca obligatorias también las que tienen default
      // en el backend: por eso se exige la anotación `@default`.
      const sinDefault = campos.filter(
        ({ clave, obligatoria, conDefault }) => obligatoria && !conDefault && contrato.omitidas.includes(clave),
      );
      expect(sinDefault).toEqual([]);
    });
  });
});

describe("esquemaDeDto", () => {
  it("devuelve el contrato como datos junto al esquema", () => {
    const { esquema, contrato } = esquemaDeDto("OrganizationCreate")({ name: z.string() }, []);
    expect(contrato).toEqual({ dto: "OrganizationCreate", claves: ["name"], omitidas: [] });
    expect(esquema.parse({ name: "x", sobra: 1 })).toEqual({ name: "x" });
  });

  it("rechaza al compilar claves ajenas, claves sin decidir y omitidas duplicadas", () => {
    // Las tres líneas solo compilan porque el error que esperan existe:
    // `tsc --noEmit` (make web-typecheck) falla si alguna deja de darlo.
    // @ts-expect-error `nope` no es de OrganizationCreate
    esquemaDeDto("OrganizationCreate")({ name: z.string(), nope: z.string() }, []);
    // @ts-expect-error falta decidir `remember`
    esquemaDeDto("LoginRequest")({ email: z.string(), password: z.string() }, []);
    // @ts-expect-error `name` ya está en la forma
    esquemaDeDto("OrganizationCreate")({ name: z.string() }, ["name"]);
  });
});
