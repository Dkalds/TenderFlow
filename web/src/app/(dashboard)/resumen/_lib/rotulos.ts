import { formatDia, truncate } from "@/lib/utils";

const LARGO_LINEA = 19;
const LINEAS = 3;
/** Ancho medio de una letra de 14 px en seminegrita. El SVG no parte el texto ni lo mide antes de pintarlo. */
const ANCHO_LETRA = 7.7;
export const ALTO_LINEA = 18;

/** El nombre en líneas cortas, sin cortar palabras y con elipsis si no cabe entero. */
export function partirRotulo(texto: string): string[] {
  const lineas: string[] = [];
  for (const palabra of texto.split(/\s+/)) {
    const ultima = lineas.at(-1);
    if (ultima && `${ultima} ${palabra}`.length <= LARGO_LINEA) lineas[lineas.length - 1] = `${ultima} ${palabra}`;
    else lineas.push(truncate(palabra, LARGO_LINEA));
  }
  if (lineas.length <= LINEAS) return lineas;
  return [...lineas.slice(0, LINEAS - 1), `${lineas[LINEAS - 1].slice(0, LARGO_LINEA - 1)}…`];
}

export const cajaDeLineas = (lineas: readonly string[]) => ({
  ancho: Math.max(...lineas.map((l) => l.length)) * ANCHO_LETRA,
  alto: lineas.length * ALTO_LINEA,
});

/** «8 al 12 de enero», «30 de enero al 3 de febrero» u «8 de enero». */
export function tramoEnPalabras(desde: string, hasta: string): string {
  const entero = (dia: string) => formatDia(dia, { day: "numeric", month: "long" });
  if (desde === hasta) return entero(desde);
  const mismoMes = desde.slice(0, 7) === hasta.slice(0, 7);
  return `${mismoMes ? formatDia(desde, { day: "numeric" }) : entero(desde)} al ${entero(hasta)}`;
}
