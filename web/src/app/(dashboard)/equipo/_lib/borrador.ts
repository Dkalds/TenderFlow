import type { Schemas } from "@/lib/api-types";

/** Lo que distingue una referencia de otra: su expediente o, si no se sabe, el órgano y el año. */
export const claveReferencia = ({ expediente_id, organo, anio }: Schemas["OrganizationReferencia"]) =>
  expediente_id || `${organo}:${anio}`;

/** El NIF como lo guarda la API, que rechaza la lista entera si uno se repite. */
export const claveNif = ({ nif }: Schemas["OrganizationNif"]) => nif.replace(/[\s.-]/g, "").toUpperCase();

/**
 * El borrador, más lo que se guardó por otro lado desde su último cambio. El PUT
 * reemplaza la lista entera: sin esto, guardarlo borraría lo que se acaba de importar.
 */
export function conLoGuardadoDespues<T>(
  borrador: T[],
  /** Lo guardado cuando se hizo el último cambio: lo que falte de aquí lo quitó quien edita. */
  base: T[],
  guardado: T[],
  clave: (fila: T) => string,
): T[] {
  const conocidas = new Set([...base, ...borrador].map(clave));
  return [...borrador, ...guardado.filter((fila) => !conocidas.has(clave(fila)))];
}
