import { ENTRADA } from "../../_lib/en-plazo/catalogo";
import type { Columna } from "../../_lib/en-plazo/filtros";

/**
 * Las casillas y «Licitación» se quedan a la vista al desplazar la tabla de lado. Solo
 * mientras está desplazada (`data-desplazada` en la caja): fijar dos celdas por fila
 * cuesta al bajar, y sin desplazar no se nota.
 */
export const FIJA =
  "group-data-desplazada/caja:sticky group-data-desplazada/caja:z-[1] group-data-desplazada/caja:[background:inherit]";
/** La línea que separa las fijas de las que pasan por debajo. */
export const FIJA_ULTIMA =
  "group-data-desplazada/caja:after:bg-divider group-data-desplazada/caja:after:absolute group-data-desplazada/caja:after:inset-y-0 group-data-desplazada/caja:after:right-0 group-data-desplazada/caja:after:w-px group-data-desplazada/caja:after:content-['']";

/** Un campo de los menús y de la hoja del móvil: su fondo es el del panel, así que lo que lo dibuja es el borde. */
export const CAMPO_DE_MENU = "border-muted-foreground/70 h-8 px-2 max-md:h-11";

/** El ancho de las tres que quedan con la ficha al lado. */
const ANCHO_CON_FICHA: Partial<Record<Columna, string>> = { importe: "w-32", cierre: "w-32", score: "w-30" };
/** El ancho de una columna; lo que sobra es para «Licitación». */
export const anchoDe = (columna: Columna, conFicha: boolean): string =>
  (conFicha && ANCHO_CON_FICHA[columna]) || ENTRADA[columna].ancho;

/**
 * Con más columnas de las que caben, la tabla se desplaza. Los valores de reserva son los de
 * las columnas de entrada: sin ellos, lo que pinta el servidor cambiaría de ancho al hidratar.
 */
export const ANCHO_MINIMO = "min-w-[var(--minimo,70rem)] max-xl:min-w-[var(--minimo-estrecho,58rem)]";

/** Cuánto mide como poco la tabla con estas columnas: lo que suman, las casillas y unos 220 px de título. */
export function minimosDe(columnas: readonly Columna[]): Readonly<Record<string, string>> {
  // «w-44 max-xl:w-36»: el de siempre y, si lo tiene, el estrecho.
  const anchos = columnas.map((c) => [...ENTRADA[c].ancho.matchAll(/w-(\d+)/g)].map(([, n]) => Number(n)));
  const suma = (cual: 0 | -1, base: number) => `${anchos.reduce((total, de) => total + de.at(cual)!, base) / 4}rem`;
  return { "--minimo": suma(0, 78), "--minimo-estrecho": suma(-1, 70) };
}
