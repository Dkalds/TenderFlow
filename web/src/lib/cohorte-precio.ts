import { formatNumber } from "@/lib/utils";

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

/**
 * «39 adjudicaciones parecidas». No son contratos: de uno con lotes cuenta cada lote.
 * Sin el mismo CPV, decir «parecidas» sería mucho decir.
 */
export function adjudicacionesDeCohorte(n: number, cohort: readonly string[] | undefined): string {
  const cuantas = `${formatNumber(n)} ${n === 1 ? "adjudicación" : "adjudicaciones"}`;
  if (cohort?.includes("cpv4")) return `${cuantas} ${n === 1 ? "parecida" : "parecidas"}`;
  return `${cuantas} ${cohort?.includes("importe") ? "de importe parecido" : "de todo el mercado"}`;
}

export function criteriosDeCohorte(cohort: readonly string[] | undefined): string[] {
  return (cohort ?? []).map((clave) => CRITERIO_COHORTE[clave] ?? clave);
}
