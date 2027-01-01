/**
 * Tipos del contrato de Competidores.
 *
 * Salen del OpenAPI generado, no de una declaración a mano. Hasta 2026-10 esta
 * pantalla escribía sus propios `interface`, y el compilador no vio que leía
 * dos campos (`cobertura_ofertas_pct`, `top_competidor`) que la respuesta nunca
 * trajo: con tipos a mano, un nombre que el backend no envía compila igual.
 */

import type { Schemas } from "@/lib/api-types";

export type Competitor = Schemas["CompetitorEntry"];

export type HeatmapEntry = Schemas["HeatmapCcaaCell"];

/**
 * La respuesta de `/analytics/competitors`.
 *
 * `cobertura_ofertas_pct` es el denominador de `pct_oferta_unica`: qué parte de
 * las licitaciones trae el número de ofertantes. Puede no venir (`null` = sin
 * medir, o un backend desplegado anterior al campo); sin él, la pregunta por la
 * oferta única se abstiene (`lib/cobertura`), que es la salida segura.
 */
export type CompetitorsData = Schemas["CompetitorResult"];

/** La medida que ordena a los competidores y da tamaño a su terreno en el mapa. */
export type Metrica = "importe" | "count";

/**
 * Lo mínimo que necesita una fila para ser buscable: su nombre y las identidades
 * bajo las que aparece en la fuente.
 */
export interface Searchable {
  nombre: string;
  nif?: string | null;
  nifs?: string[];
  nombres_variantes?: string[];
}
