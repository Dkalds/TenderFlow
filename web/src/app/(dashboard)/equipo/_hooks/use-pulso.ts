"use client";

import { useQuery } from "@tanstack/react-query";
import type { OrganizacionActiva } from "@/hooks/use-organization";
import { apiGet } from "@/lib/api-client";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { pursuitKeys } from "@/lib/query-keys";

/** Las ofertas abiertas del equipo: quién las lleva y qué se ha movido en dos semanas. */
export function usePulsoEquipo(organizationId: OrganizacionActiva) {
  return useQuery({
    queryKey: pursuitKeys.pulso(organizationId),
    queryFn: ({ signal }) =>
      apiGet("/api/v1/pursuits/pulso", { params: { query: { organization_id: organizationId } }, signal }),
    enabled: organizationId != null,
    staleTime: 60_000,
    meta: META_ERROR_EN_LINEA,
  });
}
