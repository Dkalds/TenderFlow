/**
 * Ir de una cara a otra de Licitaciones con los mismos filtros. Aparte de
 * `modo-licitaciones.ts`, que lo carga el marco y entra en todas las pantallas.
 */
import { estaCerrada } from "@/lib/estados";
import { PARAMETRO_HISTORICO, yaPaso } from "@/lib/modo-licitaciones";

/** Los mismos filtros sobre todo lo publicado, cerradas incluidas. */
export const hrefHistorico = (comunes: Readonly<Record<string, string>>): string =>
  `/detalle?${new URLSearchParams({ ...comunes, [PARAMETRO_HISTORICO]: "1" })}`;

/** Los mismos filtros sobre lo que está en plazo: sin lo que solo existe en el histórico. */
export function hrefEnPlazo(comunes: Readonly<Record<string, string>>): string {
  const { estado, cierre_hasta: hasta, ...resto } = comunes;
  const estados = (estado ?? "").split(",").filter((codigo) => codigo && !estaCerrada(codigo));
  const query = new URLSearchParams({
    ...resto,
    ...(estados.length && { estado: estados.join(",") }),
    ...(hasta && !yaPaso(hasta) && { cierre_hasta: hasta }),
  }).toString();
  return query ? `/detalle?${query}` : "/detalle";
}
