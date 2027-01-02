import { ENTRADA } from "../../_lib/en-plazo/catalogo";
import { DE_ENTRADA } from "../../_lib/en-plazo/entrada";
import type { Estado } from "../../_lib/en-plazo/estado";
import type { Columna } from "../../_lib/en-plazo/filtros";
import { DE_MARCOS } from "../../_lib/en-plazo/vistas";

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
export const ANCHO_MINIMO =
  "min-w-[var(--minimo,70rem)] max-xl:min-w-[var(--minimo-estrecho,58rem)] max-lg:min-w-[var(--minimo-tableta,38.75rem)]";

/**
 * Las que en una tableta (`max-lg`) no caben: con las cinco de entrada, la que ordena quedaba
 * fuera. Se quedan tantas como con la ficha al lado: las que ordenan, por su prioridad, y detrás
 * las de la ficha. Con las del atajo «Marcos y SDA», más anchas, la primera que ordena y las
 * suyas: con las dos de basados, el cierre se cortaba. Elegidas a mano salen todas.
 */
export function noCaben({ plazo, columnas, orden }: Estado): readonly Columna[] {
  const puestas = (fijas: readonly Columna[]) => fijas.join() === columnas.join();
  const deMarcos = DE_MARCOS.columnas.some(puestas);
  if (!deMarcos && !puestas(DE_ENTRADA[plazo].columnas)) return [];
  const primero = deMarcos ? DE_MARCOS.enTableta : DE_ENTRADA[plazo].conFicha;
  const ordenan = orden.flatMap(({ por }) => columnas.filter((c) => c === por));
  const caben = [...new Set([...(deMarcos ? ordenan.slice(0, 1) : ordenan), ...primero])].slice(0, primero.length);
  return columnas.filter((c) => !caben.includes(c));
}

/**
 * Cuánto mide como poco la tabla con estas columnas: lo que suman, las casillas y unos 220 px
 * de título (unos 155 en una tableta, y sin las que no caben).
 */
export function minimosDe(columnas: readonly Columna[], fuera: readonly Columna[]): Readonly<Record<string, string>> {
  const suma = (de: readonly Columna[], cual: 0 | -1, base: number) => {
    // «w-44 max-xl:w-36»: el de siempre y, si lo tiene, el estrecho.
    const anchos = de.map((c) => Number([...ENTRADA[c].ancho.matchAll(/w-(\d+)/g)].at(cual)![1]));
    return `${anchos.reduce((total, ancho) => total + ancho, base) / 4}rem`;
  };
  return {
    "--minimo": suma(columnas, 0, 78),
    "--minimo-estrecho": suma(columnas, -1, 70),
    "--minimo-tableta": suma(
      columnas.filter((c) => !fuera.includes(c)),
      -1,
      61,
    ),
  };
}
