/**
 * Los criterios con los que `services/ml/pricing_scenarios.py` elige las
 * adjudicaciones comparables (`cohort`), dichos como se dirían en una reunión.
 * Uno que no esté aquí se enseña tal cual llega: mejor la clave que nada.
 */
const CRITERIO_COHORTE: Record<string, string> = {
  organo: "mismo órgano",
  cpv4: "mismo CPV (4 dígitos)",
  importe: "importe parecido",
  competencia: "competencia parecida",
  global: "todo el mercado, sin filtrar",
};

export function criteriosDeCohorte(cohort: readonly string[] | undefined): string[] {
  return (cohort ?? []).map((clave) => CRITERIO_COHORTE[clave] ?? clave);
}
