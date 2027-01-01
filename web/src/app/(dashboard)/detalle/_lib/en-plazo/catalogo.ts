/**
 * Las columnas de Licitaciones, una entrada por cada una. De aquí salen sus filtros, sus
 * parámetros de la URL, los menús, el titular, las celdas y el fichero que se exporta: una
 * columna nueva es una entrada más. El orden es el de los menús y el de la frase del titular.
 */
import { COMPRA } from "./catalogo-compra";
import { TRAMITE } from "./catalogo-tramite";
import { FAMILIAS, type EntradaColumna, type EntradaDimension, type EntradaMagnitud, type Familia } from "./columna";

const CATALOGO = { ...COMPRA, ...TRAMITE };

export type Columna = keyof typeof CATALOGO;
/** Las que se filtran eligiendo valores, dentro o fuera. */
export type Dimension = {
  [C in Columna]: (typeof CATALOGO)[C]["clase"] extends "valores" ? C : never;
}[Columna];
/** Las que se filtran con un tramo. */
export type Magnitud = Exclude<Columna, Dimension>;

export const ENTRADA: Readonly<Record<Columna, EntradaColumna>> = CATALOGO;
export const DIMENSION: Readonly<Record<Dimension, EntradaDimension>> = CATALOGO;
export const MAGNITUD: Readonly<Record<Magnitud, EntradaMagnitud>> = CATALOGO;

export const COLUMNAS = Object.keys(CATALOGO) as readonly Columna[];
export const DIMENSIONES = COLUMNAS.filter((c): c is Dimension => ENTRADA[c].clase === "valores");
export const MAGNITUDES = COLUMNAS.filter((c): c is Magnitud => ENTRADA[c].clase === "tramo");

export const esColumna = (texto: string): texto is Columna => (COLUMNAS as readonly string[]).includes(texto);
export const esDimension = (texto: string): texto is Dimension => (DIMENSIONES as readonly string[]).includes(texto);

/** Lo que se ofrece en los menús: las columnas y, donde también filtra, la etiqueta. */
export type Opcion = Columna | "etiqueta";

/** Unas opciones repartidas por familias, en el orden del catálogo. */
export function porFamilias<O extends Opcion>(opciones: readonly O[]): { nombre: string; opciones: readonly O[] }[] {
  return (Object.keys(FAMILIAS) as Familia[])
    .map((familia) => ({
      nombre: FAMILIAS[familia],
      // La etiqueta la pone cada empresa.
      opciones: opciones.filter((o) => (o === "etiqueta" ? "empresa" : ENTRADA[o as Columna].familia) === familia),
    }))
    .filter((grupo) => grupo.opciones.length > 0);
}

/** Los importes, las cuentas y los porcentajes van a la derecha; las fechas y el Score, que tiene su dibujo, no. */
export const esCifra = (c: Columna | "titulo"): boolean => {
  const entrada = c === "titulo" ? null : ENTRADA[c];
  return entrada?.clase === "tramo" && entrada.unidad !== "dia" && entrada.unidad !== "puntos";
};
