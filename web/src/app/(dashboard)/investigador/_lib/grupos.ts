/**
 * La lista partida por **cuánto casa** cada resultado, y cuántos hay.
 *
 * La API ya devuelve los resultados en ese orden (`services/investigador/busqueda.py`):
 * primero lo que tiene todas las palabras —en el anuncio o en su pliego—,
 * después lo que solo se parece por significado y al final lo que tiene una
 * parte. Sin rótulo entre medias, quien pedía «ciberseguridad hospital» leía
 * una licitación de limpieza de un hospital como si fuera una respuesta.
 */

import { formatNumber } from "@/lib/utils";
import type { Interpretacion, SearchResult } from "./types";

const GRUPOS: readonly { titulo: string; casa: (r: SearchResult) => boolean }[] = [
  {
    titulo: "Con todas tus palabras",
    casa: (r) => r.terminos_ausentes.length === 0 && !soloPorSignificado(r),
  },
  { titulo: "Parecidos por significado", casa: soloPorSignificado },
  { titulo: "Solo con parte de tus palabras", casa: (r) => r.terminos_ausentes.length > 0 && !soloPorSignificado(r) },
];

/** Llegó por parecerse, no por contener las palabras. */
export function soloPorSignificado(r: SearchResult): boolean {
  return r.coincide_en.length === 1 && r.coincide_en[0] === "significado";
}

export interface GrupoDeResultados {
  titulo: string;
  resultados: SearchResult[];
}

/** Los grupos que tienen algo, en el orden de la lista. */
export function agrupar(resultados: SearchResult[]): GrupoDeResultados[] {
  return GRUPOS.map(({ titulo, casa }) => ({ titulo, resultados: resultados.filter(casa) })).filter(
    (g) => g.resultados.length > 0,
  );
}

/**
 * El encabezado de la lista.
 *
 * Con el total de la API dice cuántos anuncios hay, no cuántos caben en la
 * pantalla. Sin él (el último recurso no cuenta), cuántos se enseñan.
 */
export function encabezado({
  enPantalla,
  hayMas,
  total,
  source,
  interpretacion,
}: {
  enPantalla: number;
  hayMas: boolean;
  total: number | null;
  source: string | null;
  interpretacion: Interpretacion | null;
}): string {
  if (total == null) {
    return `${hayMas ? "Los primeros " : ""}${enPantalla} ${enPantalla === 1 ? "resultado" : "resultados"}`;
  }
  if (source === "filtros") {
    return total === 0 ? "Ninguna licitación" : `${formatNumber(total)} ${total === 1 ? "licitación" : "licitaciones"}`;
  }
  const terminos = interpretacion?.terminos ?? [];
  const casan =
    terminos.length === 0
      ? "con lo que buscas"
      : terminos.length === 1
        ? `con «${terminos[0]}»`
        : "con todas tus palabras";
  return total === 0
    ? `Ningún anuncio ${casan}`
    : `${formatNumber(total)} ${total === 1 ? "anuncio" : "anuncios"} ${casan}`;
}
