"use client";

/** Las organizaciones que usan Outvey, sus señales y el piloto (`GET /admin/organizaciones`). */

import { useQuery } from "@tanstack/react-query";
import { apiGet } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { adminKeys } from "@/lib/query-keys";

export type PanelClientes = Schemas["PanelClientes"];
export type OrganizacionCliente = Schemas["OrganizacionCliente"];
export type PersonaCliente = Schemas["PersonaCliente"];

export function useOrganizaciones() {
  return useQuery({
    queryKey: adminKeys.organizaciones,
    queryFn: () => apiGet("/api/v1/admin/organizaciones"),
    staleTime: 60_000,
    // El fallo lo dice la tarjeta: sin toast encima.
    meta: META_ERROR_EN_LINEA,
  });
}
