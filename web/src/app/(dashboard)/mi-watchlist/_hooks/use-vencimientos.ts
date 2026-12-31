"use client";

import { useQuery } from "@tanstack/react-query";
import { organizacionResuelta, useActiveOrganizationId } from "@/hooks/use-organization";
import { apiGet } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { watchlistKeys } from "@/lib/query-keys";

export type Vencimiento = Schemas["VencimientoDeRegla"];

/** Los contratos que encajan en tus reglas y se acaban en doce meses (lo fija la API), los primeros en vencer delante. */
export function useVencimientos() {
  const organizationId = useActiveOrganizationId();
  return useQuery({
    queryKey: watchlistKeys.vencimientos(organizationId),
    queryFn: () =>
      apiGet("/api/v1/watchlist/rules/vencimientos", {
        // 50 es el tope de la API: con una petición basta para ver cuatro y para desplegar el resto.
        params: { query: { limit: 50, organization_id: organizationId ?? undefined } },
      }),
    enabled: organizacionResuelta(organizationId),
    // Una fecha de fin de contrato no cambia en la visita, y contarlas tarda.
    staleTime: 10 * 60_000,
    meta: META_ERROR_EN_LINEA,
  });
}
