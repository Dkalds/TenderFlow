"use client";

import { useQuery } from "@tanstack/react-query";
import { organizacionResuelta, useActiveOrganizationId } from "@/hooks/use-organization";
import { fetchWithAuth } from "@/lib/api-client";
import type { LicitacionesCursorPage, Schemas } from "@/lib/api-types";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { licitacionesKeys, radarKeys } from "@/lib/query-keys";
import { conOrganizacion, diaISO } from "@/lib/utils";

/** Las cinco más recientes de las que cierran desde hoy y cumplen los criterios, y el Score de cada una. */
export function useLicitacionesQueSeguir(criterios: Record<string, string>) {
  const organizationId = useActiveOrganizationId();
  const params = { ...criterios, solo_abiertas: "true", cierre_desde: diaISO(), limit: "5" };
  const { data, error, refetch } = useQuery({
    queryKey: licitacionesKeys.list(params),
    queryFn: ({ signal }) =>
      fetchWithAuth<LicitacionesCursorPage>(`/api/v1/licitaciones/cursor?${new URLSearchParams(params)}`, { signal }),
    staleTime: 30_000,
    meta: META_ERROR_EN_LINEA,
  });
  const ids = data?.items.map((item) => item.id_externo) ?? [];
  // Aparte: la lista no lo espera, y si falla sale sin él.
  const { data: puntuadas } = useQuery({
    queryKey: radarKeys.scoringBatch(organizationId, ids),
    queryFn: ({ signal }) =>
      fetchWithAuth<Schemas["ScoringResult"]>(
        conOrganizacion("/api/v1/analytics/scoring", organizationId, { ids: ids.join(",") }),
        { signal },
      ),
    enabled: ids.length > 0 && organizacionResuelta(organizationId),
    staleTime: 5 * 60_000,
    meta: META_ERROR_EN_LINEA,
  });
  return {
    items: data?.items,
    scoreDe: new Map(puntuadas?.opportunities?.map(({ id_externo: id, score }) => [id, score])),
    error,
    refetch,
  };
}
