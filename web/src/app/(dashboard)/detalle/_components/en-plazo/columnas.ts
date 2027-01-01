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

/** Ancho de cada columna; lo que sobra es para «Licitación». Por debajo de 1280 px, las de entrada se aprietan para caber. */
export const ANCHO: Readonly<Record<Columna, string>> = {
  tecnologia: "w-44 max-xl:w-36",
  ccaa: "w-42 max-xl:w-32",
  organo: "w-56",
  importe: "w-40 max-xl:w-32",
  cierre: "w-44 max-xl:w-32",
  score: "w-32 max-xl:w-30",
  tipo: "w-36",
  procedimiento: "w-44",
  estado: "w-36",
  provincia: "w-36",
  publicacion: "w-40",
};
/** Las tres que quedan con la ficha al lado. */
export const ANCHO_CON_FICHA: Partial<Record<Columna, string>> = { importe: "w-32", cierre: "w-32", score: "w-30" };

/** Con más columnas de las que caben, la tabla se desplaza: el título conserva unos 260 px. */
const MINIMOS = [
  "min-w-80",
  "min-w-128",
  "min-w-168",
  "min-w-210",
  "min-w-252",
  "min-w-280 max-xl:min-w-232",
  "min-w-324",
  "min-w-364",
  "min-w-404",
  "min-w-444",
  "min-w-484",
  "min-w-524",
];
export const anchoMinimo = (columnas: number) => MINIMOS[Math.min(columnas, MINIMOS.length - 1)];
