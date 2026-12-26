/**
 * Formas que se mueven entre la página del Investigador y sus piezas.
 *
 * El resultado y lo entendido de la frase salen del contrato generado
 * (`POST /api/v1/search/semantic`): la vista no declara su propia copia. Hasta
 * 2026-10 lo hacía —con `description` junto a `descripcion`, `organo` junto a
 * `organo_contratacion`, todo opcional— y por eso la tarjeta no enseñaba el
 * estado, la comunidad ni la fecha que la API llevaba meses devolviendo.
 */

import type { Interpretacion, SemanticHit, SemanticSearchResponse, TramoTexto } from "@/lib/api-types";

export type SearchResult = SemanticHit;
export type { Interpretacion, SemanticSearchResponse, TramoTexto };

/** Una dimensión de la frase que se puede quitar por separado (`omitir`). */
export type Filtro = NonNullable<Interpretacion["ignorado_por_ambito"]>[number];
export type Orden = Interpretacion["orden"];

/** Los valores que admite la URL; `satisfies` los ata al contrato. */
export const FILTROS = [
  "en_plazo",
  "solo_abiertas",
  "lugar",
  "importe",
  "publicacion",
  "cierre",
  "procedimiento",
  "organo",
] as const satisfies readonly Filtro[];

/** Los órdenes de la lista, con el nombre que ve quien busca. */
export const ORDENES = [
  { value: "relevancia", label: "Relevancia" },
  { value: "recientes", label: "Más recientes" },
  { value: "plazo", label: "Cierran antes" },
  { value: "importe", label: "Mayor importe" },
] as const satisfies readonly { value: Orden; label: string }[];

/** Ajustes que el usuario persiste en `localStorage`, no en el servidor. */
export interface InvestigadorConfig {
  topK: number;
  /**
   * «Tipo de coincidencia»: cuánto pesa el significado al completar la lista
   * con lo que se parece a la consulta sin usar sus palabras; viaja como
   * `alpha`, y a 0 no se completa. Lo que casa con todas las palabras va
   * primero siempre. El control solo aparece si una respuesta ha llegado por
   * ese camino.
   */
  alpha: number;
  model: string;
  /**
   * La búsqueda aplica el ámbito de la barra. Por defecto sí, como en el resto
   * de pantallas. Se llamó `useGlobalFilters` y arrancaba apagado: guardar
   * cualquier otro ajuste dejaba escrito ese `false`, así que el valor viejo no
   * es una decisión de nadie y no se lee.
   */
  aplicarAmbito: boolean;
}
