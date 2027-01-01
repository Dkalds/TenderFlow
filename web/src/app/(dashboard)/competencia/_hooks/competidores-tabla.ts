/** La búsqueda y las identidades de un competidor, como funciones puras. */

import { foldText } from "@/lib/utils";

import { nombreEmpresa } from "../_lib/nombre-empresa";
import type { Competitor, Searchable } from "./competidores-types";

/**
 * Filtra por texto libre, sin tildes ni mayúsculas, mirando también NIFs y variantes.
 *
 * Un competidor fusionado se busca por cualquiera de sus identidades: escribir
 * el NIF de una filial tiene que encontrar el grupo. Y por su nombre como se ve.
 */
export function filterBySearch<T extends Searchable>(items: T[], search: string): T[] {
  if (!search) return items;
  const q = foldText(search);
  return items.filter((c) =>
    foldText(
      [nombreEmpresa(c.nombre), c.nombre, c.nif, ...(c.nifs ?? []), ...(c.nombres_variantes ?? [])]
        .filter(Boolean)
        .join(" "),
    ).includes(q),
  );
}

/**
 * Identidades del maestro que representan al mismo competidor analítico.
 *
 * El perfil siempre agrega todas —el usuario nunca elige cuál abrir—, así que
 * se deduplica `empresa_id` con `empresa_ids`.
 */
export function drillDownIds(company: Competitor | null): number[] {
  if (!company) return [];
  const ids = new Set<number>();
  if (company.empresa_id != null) ids.add(company.empresa_id);
  for (const id of company.empresa_ids ?? []) ids.add(id);
  return [...ids];
}
