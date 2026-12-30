import type { Schemas } from "@/lib/api-types";

/**
 * Ni una oportunidad en todo el histórico, sea cual sea el periodo. Las abiertas
 * son las que cuenta el valor ponderado más las que deja fuera; las cerradas
 * (ganadas, perdidas o retiradas), la `n` de la primera etapa, que cuenta todas.
 */
export function sinOportunidades(cuadro: Schemas["CuadroDireccion"]): boolean {
  const pipeline = cuadro.tarjetas?.find((tarjeta) => tarjeta.clave === "valor_ponderado");
  return (
    pipeline?.n === 0 &&
    cuadro.pipeline_sin_importe === 0 &&
    cuadro.pipeline_plazo_vencido === 0 &&
    cuadro.probabilidades_etapa?.[0]?.n === 0
  );
}
