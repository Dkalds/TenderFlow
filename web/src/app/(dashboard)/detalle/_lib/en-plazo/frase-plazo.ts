/** Qué licitaciones pide una frase: las abiertas, las cerradas o todas. Sobre texto ya sin tildes ni mayúsculas. */
import type { Plazo } from "@/lib/plazo-licitaciones";
import { leerFechas } from "./frase-fechas";
import { NIEGA, noDetras, type Trozo } from "./frase-negacion";

/** «También las cerradas»: esas además de las que hay. */
const ADEMAS = /(?<![a-z])(?:tambien|ademas|inclu[a-z]+)(?: (?:de|con|las))* $/;
const PLAZOS = "abiertas|cerrad[ao]s|cerraron|adjudicad[ao]s|adjudicaron|(?<=(?:^|[^a-z])sin )adjudica(?:r|tario)";

/** El plazo que se nombra. «Adjudicadas» vale entre todas; «cerradas», no. */
export function plazoDicho(texto: string, hoy: number, actual: Plazo, detras: readonly Trozo[]): Plazo | null {
  // «Abiertos» no: son los procedimientos.
  const vistos = texto.matchAll(new RegExp(`(?<![a-z])(?:${PLAZOS})(?![a-z])`, "g"));
  const dichos = [...vistos].map(({ 0: dicho, index }): Plazo | null => {
    if (dicho.startsWith("adjudic")) return actual === "todas" ? null : "cerradas";
    const antes = texto.slice(0, index);
    const niega = NIEGA.test(antes) || noDetras(texto, index, detras) > 0;
    // «Menos las cerradas este año» niega la fecha, no que hayan cerrado.
    if (niega && leerFechas(texto, hoy, actual, detras).conFecha(index)) return null;
    if (!niega && ADEMAS.test(antes)) return "todas";
    return (dicho === "abiertas") !== niega ? "abiertas" : "cerradas";
  });
  const lasDos = dichos.includes("abiertas") && dichos.includes("cerradas");
  return lasDos || dichos.includes("todas") ? "todas" : (dichos[0] ?? null);
}
