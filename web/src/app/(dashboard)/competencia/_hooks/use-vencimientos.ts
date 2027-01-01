"use client";

/** Los contratos que se les acaban a los competidores en los próximos doce meses, los mayores primero. */

import { useQuery } from "@tanstack/react-query";

import { fetchWithAuth } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { useFilterParams } from "@/lib/filters";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { renovacionesKeys } from "@/lib/query-keys";

export type Vencimiento = Schemas["Renovacion"];

/** Cuántos se piden: con tantos de vuelta, puede haber más. */
export const TOPE_VENCIMIENTOS = 50;
const MESES = 12;

/**
 * Con la comunidad del ámbito y la tecnología que se está mirando. Con `empresaIds`,
 * solo los de esa empresa; una lista vacía no pide nada. `sinAmbito` no aplica ninguno
 * de sus filtros: el histórico completo de una empresa.
 */
export function useVencimientos(
  tecnologia: string | undefined,
  empresaIds?: readonly number[],
  { sinAmbito = false }: { sinAmbito?: boolean } = {},
) {
  const delAmbito = useFilterParams();
  const ambito = sinAmbito ? {} : delAmbito;
  const params: Record<string, string> = {
    months: String(MESES),
    order_by: "importe",
    limit: String(TOPE_VENCIMIENTOS),
  };
  if (ambito.ccaa) params.ccaa = ambito.ccaa;
  if (ambito.importe_min) params.min_importe = ambito.importe_min;
  if (tecnologia) params.tecnologia = tecnologia;
  if (empresaIds) params.empresa_ids = empresaIds.join(",");

  return useQuery({
    queryKey: renovacionesKeys.lista(MESES, params),
    queryFn: ({ signal }) =>
      fetchWithAuth<Schemas["RenovacionesResult"]>(`/api/v1/competitive/renovaciones?${new URLSearchParams(params)}`, {
        signal,
      }),
    select: (respuesta) => respuesta.items ?? [],
    enabled: !empresaIds || empresaIds.length > 0,
    staleTime: 5 * 60 * 1000,
    meta: META_ERROR_EN_LINEA,
  });
}
