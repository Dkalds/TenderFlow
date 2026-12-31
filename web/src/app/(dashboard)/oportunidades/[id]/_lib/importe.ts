import type { Pursuit } from "@/hooks/use-pursuits";
import type { LicitacionDetail } from "@/lib/api-types";

/**
 * El importe de lo que se licita: el del lote si la oportunidad es de un lote,
 * porque es sobre ese presupuesto sobre el que se puja (S3.1). Un lote que el
 * pliego ya no publica no tiene importe propio que enseñar: la etiqueta dice que
 * el que se ve es el del expediente, igual que los escenarios.
 *
 * `importe` es la base sin IVA en lo ingerido desde `v113` y puede no serlo en
 * lo anterior (ADR-032): por eso la etiqueta no afirma «sin IVA».
 */
export function importeDeOportunidad(pursuit: Pursuit, licitacion: LicitacionDetail | undefined) {
  const lote = pursuit.lote_numero
    ? licitacion?.lotes?.find((candidato) => candidato.numero === pursuit.lote_numero)
    : undefined;
  if (lote) return { importe: lote.importe, etiqueta: `Importe del lote ${pursuit.lote_numero}` };
  return {
    importe: licitacion?.importe,
    etiqueta: pursuit.lote_numero ? "Importe del expediente" : "Importe de licitación",
  };
}
