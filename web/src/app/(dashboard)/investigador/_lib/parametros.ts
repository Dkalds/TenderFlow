/** Lo que la dirección guarda del Investigador: la búsqueda por palabras y la conversación. */

import { parseAsArrayOf, parseAsJson, parseAsString, parseAsStringLiteral, useQueryStates } from "nuqs";
import { leerFicha, type Ficha } from "./ficha";
import { FILTROS, ORDENES } from "./types";

const PARAMETROS = {
  consulta: parseAsString.withDefault(""),
  tal_cual: parseAsString.withDefault(""),
  /** Filtros de la frase que se quitaron con su «×». */
  sin: parseAsArrayOf(parseAsStringLiteral(FILTROS)).withDefault([]),
  /** Orden elegido en la lista; sin él, el que diga la frase. */
  orden: parseAsStringLiteral(ORDENES.map((o) => o.value)),
  /** «Buscar como palabras»: la frase no va a la IA. */
  palabras: parseAsString.withDefault(""),
  /** Las frases de las que parte `consulta`, de la más antigua a la última. */
  antes: parseAsArrayOf(parseAsString).withDefault([]),
  /** Los filtros de los que parte `consulta` o, con `corregida`, los que se consultan tal cual. */
  ficha: parseAsJson<Ficha>(leerFicha),
  corregida: parseAsString.withDefault(""),
};

/** Deja atrás lo que era de la consulta anterior. */
export const DE_CERO = {
  tal_cual: null,
  sin: null,
  orden: null,
  palabras: null,
  antes: null,
  ficha: null,
  corregida: null,
} as const;

/**
 * `push`: cada consulta es una entrada del historial, así que «atrás» vuelve a
 * la búsqueda anterior y no a la pantalla de antes del Investigador.
 */
export function useParametros() {
  return useQueryStates(PARAMETROS, { history: "push", shallow: true });
}
