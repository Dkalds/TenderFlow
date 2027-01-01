/**
 * El cruce por identidad que marca en el mapa y en la tabla las empresas que vigilas. Cuáles son
 * y qué han hecho lo dice el backend (`/competitive/watchlist/movimientos`).
 */

import type { Schemas } from "@/lib/api-types";

import type { Competitor } from "./competidores-types";

export type Movimientos = Schemas["MovimientosVigiladasResult"];

export function idsVigiladas(data: Movimientos | undefined): Set<number> {
  return new Set((data?.empresas ?? []).map((empresa) => empresa.empresa_id));
}

/**
 * ¿Es una de esas, las que vigilas o las tuyas? Una agrupación lo es si lo es cualquiera
 * de las identidades del maestro que suma; una empresa sin identidad, nunca.
 */
export function esUnaDe(c: Competitor, ids: ReadonlySet<number>): boolean {
  if (c.empresa_id != null && ids.has(c.empresa_id)) return true;
  return (c.empresa_ids ?? []).some((id) => ids.has(id));
}
