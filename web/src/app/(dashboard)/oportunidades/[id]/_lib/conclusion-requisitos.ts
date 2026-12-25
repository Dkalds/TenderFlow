/** Con la ficha sin extraer aún puede haber requisitos: los que publica PLACSP. */
export const pliegoLeido = (estado: string | null | undefined) => estado === "extracted" || estado === "needs_review";

/**
 * El titular del contraste: manda lo que impide presentarse. El pleno solo se
 * afirma si se leyó el pliego y ninguna familia quedó sin requisitos.
 */
export function conclusionRequisitos(d: {
  ficha_estado?: string | null;
  requisitos_extraidos: number;
  no_cumple: number;
  desconocido_extraidos: number;
  familias?: readonly { sin_hechos?: boolean }[];
}): string {
  const total = d.requisitos_extraidos;
  if (total === 0) return "Aún no hay requisitos que contrastar";
  if (d.no_cumple > 0) return `No se ${d.no_cumple === 1 ? "cumple" : "cumplen"} ${d.no_cumple} de ${total} requisitos`;
  if (d.desconocido_extraidos > 0) {
    return `${d.desconocido_extraidos === 1 ? "Queda" : "Quedan"} ${d.desconocido_extraidos} de ${total} requisitos por comprobar`;
  }
  if (!pliegoLeido(d.ficha_estado)) return "Se cumple lo publicado, pero falta leer el pliego";
  if (d.familias?.some((f) => f.sin_hechos)) {
    return total === 1 ? "Se cumple el único requisito encontrado" : `Se cumplen los ${total} requisitos encontrados`;
  }
  return total === 1 ? "Se cumple el requisito del pliego" : `Se cumplen los ${total} requisitos`;
}
