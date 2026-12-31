/** Lo que se teclea en «Lo que haces» y «Lo que no quieres ver»: palabras o códigos CPV. */

import type { Schemas } from "@/lib/api-types";
import { foldText } from "@/lib/utils";

export type CpvNombre = Schemas["CpvNombre"];

const MAX_SUGERENCIAS = 5;

/** ¿Es la misma palabra? Sin distinguir mayúsculas ni tildes, como casa el backend. */
export const mismaPalabra = (a: string, b: string) => foldText(a) === foldText(b);

/** `lista` con las nuevas detrás, sin repetir ninguna. */
export function conPalabras(lista: readonly string[], nuevas: readonly string[]): string[] {
  return nuevas.reduce<string[]>(
    (todas, palabra) => (todas.some((otra) => mismaPalabra(otra, palabra)) ? todas : [...todas, palabra]),
    [...lista],
  );
}

export function sinPalabras(lista: readonly string[], fuera: readonly string[]): string[] {
  return lista.filter((palabra) => !fuera.some((otra) => mismaPalabra(otra, palabra)));
}

/**
 * Separa lo tecleado o pegado en palabras y códigos CPV: «sap, 72267100-0; abap»
 * son dos palabras y un código. El dígito de control del CPV sobra.
 */
export function leerIntereses(texto: string): { palabras: string[]; cpvs: string[] } {
  const trozos = texto
    .split(/[\n,;]+/)
    .map((trozo) => trozo.trim())
    .filter(Boolean);
  const codigo = (trozo: string) => (/^\d{4,8}(-\d)?$/.test(trozo) ? trozo.split("-")[0] : null);
  return {
    palabras: conPalabras(
      [],
      trozos.filter((trozo) => codigo(trozo) === null),
    ),
    cpvs: [...new Set(trozos.flatMap((trozo) => codigo(trozo) ?? []))],
  };
}

/** Entradas del catálogo que casan con lo tecleado, por código o por nombre. */
export function sugerirCpvs(
  tecleado: string,
  catalogo: readonly CpvNombre[],
  yaElegidos: readonly string[],
): CpvNombre[] {
  const busqueda = foldText(tecleado.trim());
  if (busqueda.length < 3) return [];
  return catalogo
    .filter(
      (entrada) =>
        !yaElegidos.includes(entrada.codigo) &&
        (entrada.codigo.startsWith(busqueda) || foldText(entrada.nombre).includes(busqueda)),
    )
    .slice(0, MAX_SUGERENCIAS);
}
