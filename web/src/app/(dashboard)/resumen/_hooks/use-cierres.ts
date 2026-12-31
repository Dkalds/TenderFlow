"use client";

import { useQuery } from "@tanstack/react-query";
import { fetchWithAuth } from "@/lib/api-client";
import type { LicitacionesCursorPage } from "@/lib/api-types";
import { useFilterParams } from "@/lib/filters";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { licitacionesKeys } from "@/lib/query-keys";

/**
 * Las licitaciones abiertas del ámbito que cierran entre dos días, las de más
 * importe primero. La ventana gana al ámbito: identifica lo que se pide.
 */
export function useCierres(
  { desde, hasta, limite }: { desde: string; hasta?: string; limite: number },
  enabled: boolean,
) {
  const params = {
    ...useFilterParams(),
    solo_abiertas: "true",
    cierre_desde: desde,
    ...(hasta && { cierre_hasta: hasta }),
    sort: "-importe",
    limit: String(limite),
  };
  return useQuery<LicitacionesCursorPage>({
    queryKey: licitacionesKeys.cierres(params),
    queryFn: ({ signal }) =>
      fetchWithAuth<LicitacionesCursorPage>(`/api/v1/licitaciones/cursor?${new URLSearchParams(params)}`, { signal }),
    staleTime: 2 * 60 * 1000,
    enabled,
    // El fallo se dice en la ficha: sin toast encima.
    meta: META_ERROR_EN_LINEA,
  });
}
