"use client";

import { useQuery } from "@tanstack/react-query";
import { organizacionResuelta, useActiveOrganizationId } from "@/hooks/use-organization";
import { apiGet } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { radarKeys } from "@/lib/query-keys";

export type AdjudicacionSubcontrata = Schemas["AdjudicacionSubcontrata"];

/** Cuántas se piden: las más recientes. Si hay más, la cabecera lo dice. */
const LIMITE = 100;

/**
 * Contratos grandes de tu perfil que acaba de ganar otra empresa. Cruza tres meses de
 * adjudicaciones con el perfil, así que solo se pide al abrir la bandeja.
 */
export function useRadarSubcontratas(abierta: boolean) {
  const organizationId = useActiveOrganizationId();
  return useQuery({
    queryKey: radarKeys.subcontratas(organizationId, LIMITE),
    queryFn: ({ signal }) =>
      apiGet("/api/v1/radar/subcontratas", {
        params: { query: { limit: LIMITE, organization_id: organizationId ?? undefined } },
        signal,
      }),
    enabled: abierta && organizacionResuelta(organizationId),
    staleTime: 5 * 60_000,
    meta: META_ERROR_EN_LINEA,
  });
}

export type RadarSubcontratasConsola = Pick<
  ReturnType<typeof useRadarSubcontratas>,
  "data" | "isPending" | "error" | "refetch"
>;
