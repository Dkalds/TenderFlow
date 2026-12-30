import type { ApiRule } from "../_hooks/watchlist-rule-types";

/** Una regla activa de resumen diario; por defecto, SAP en Madrid con CPV e importe mínimo. */
export function regla(cambios: Partial<ApiRule> = {}): ApiRule {
  return {
    id: 1,
    nombre: "SAP",
    keyword: "SAP",
    cpv: "72000000",
    min_importe: 50000,
    ccaa: "Madrid",
    frequency: "daily",
    active: true,
    ...cambios,
  } as ApiRule;
}

/** La misma, solo con palabra clave. */
export const reglaSoloPalabra = (cambios: Partial<ApiRule> = {}) =>
  regla({ cpv: null, min_importe: null, ccaa: null, ...cambios });
