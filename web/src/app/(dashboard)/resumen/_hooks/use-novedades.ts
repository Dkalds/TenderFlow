"use client";

import { useFilteredQuery } from "@/hooks/use-filtered-query";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";

/**
 * Licitaciones en plazo publicadas desde tu última visita, en el ámbito de la
 * barra (`GET /analytics/resumen/novedades`): las nuevas de la puerta
 * Licitaciones, contadas entre las mismas que su cifra.
 *
 * La última visita es la misma marca que la de la banda de Mi Watchlist, y la
 * clave empieza por `analyticsKeys.novedades`, que es lo que invalida allí
 * «Marcar todo como visto». Sin `placeholderData` (`isRealtime`): con el valor
 * del ámbito anterior en pantalla mientras llega el nuevo, la cifra mentiría.
 */
export function useNovedades() {
  return useFilteredQuery(
    ["analytics", "resumen", "novedades"],
    "/api/v1/analytics/resumen/novedades",
    // Si falla, la puerta sale sin las nuevas: sin toast encima.
    { staleTime: 60_000, meta: META_ERROR_EN_LINEA },
    { solo_abiertas: "true", en_plazo: "true" },
    true,
  );
}
