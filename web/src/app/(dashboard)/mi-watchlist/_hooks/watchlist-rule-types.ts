/**
 * Formas que se cruzan entre la API de reglas y el formulario de la pantalla.
 *
 * Están aparte de `use-watchlist-rules.ts` porque las importa casi todo
 * `mi-watchlist/` —las seis piezas de `_components/` y los tres hooks—, mientras
 * que las funciones de traducción solo las usan dos. Tenerlas en el mismo
 * módulo obligaba a arrastrar el fichero entero (y su techo de 300 líneas) a
 * cualquier componente que solo necesitara nombrar un tipo.
 */

import type * as z from "zod/mini";
import type { Schemas, WatchlistRuleMatch, WatchlistRuleOut } from "@/lib/api-types";
import type { regla } from "@/lib/forms/esquemas";

export type Frequency = "immediate" | "daily" | "weekly";

/** Una opción de lista controlada de `/meta/filters` (código + etiqueta). */
export type OpcionCodificada = Schemas["OpcionCodificada"];
/** Una provincia de `/meta/filters`, con su comunidad. */
export type ProvinciaDeFiltro = Schemas["ProvinciaDeFiltro"];
/** Los catálogos de `/meta/filters` que usan los criterios de una regla. */
export type CatalogosCodificados = Record<"procedimiento" | "tipo_contrato", OpcionCodificada[]> & {
  provincia: ProvinciaDeFiltro[];
};

/** Banda comercial del Radar, de menor a mayor exigencia. */
export type Banda = "Descarte" | "Tibia" | "Atractiva" | "Caliente";

/**
 * Criterios que se afinan en el panel de edición.
 *
 * Se declaran opcionales encima de `WatchlistRuleOut` en vez de re-teclear el
 * DTO entero: la pantalla compila con el cliente viejo y con el nuevo, y no se
 * duplica la forma del contrato — que es el anti-patrón que ADR-014 prohíbe.
 */
export interface RuleCriteriosS4 {
  tecnologia: string | null;
  organo: string | null;
  procedimiento: string | null;
  tipo_contrato: string | null;
  banda_min: Banda | null;
  plazo_min_dias: number | null;
  max_importe: number | null;
  provincia: string | null;
  /** Días `AAAA-MM-DD`, los dos incluidos. */
  cierre_desde: string | null;
  cierre_hasta: string | null;
  /** «Poca competencia»: las de la ficha, como mucho. Sin estimación no casa. */
  max_ofertas_esperadas: number | null;
  /** Solo las que parecen la segunda convocatoria de otra que no se adjudicó. */
  solo_relanzadas: boolean;
}

export type ApiRule = WatchlistRuleOut & Partial<RuleCriteriosS4>;
export type MatchItem = WatchlistRuleMatch;

export interface RuleBody extends RuleCriteriosS4 {
  visibility?: ApiRule["visibility"];
  nombre: string | null;
  keyword: string | null;
  cpv: string | null;
  min_importe: number | null;
  ccaa: string | null;
  frequency: Frequency;
  active: boolean;
  ccaas?: string[];
  provincias?: string[];
  cpvs?: string[];
  tecnologias?: string[];
  excluir_organos?: string[];
  excluir_cpvs?: string[];
  webhook_id?: number | null;
}

/**
 * Valores del formulario de una regla: las claves de `WatchlistRuleBody` con
 * el valor que da cada control (casi todo cadenas; vacío es «no filtra»). Sale del
 * esquema de S7.2 en vez de declararse aquí, así que no puede divergir del
 * DTO generado.
 */
export type RuleFormState = z.input<typeof regla.esquema>;
