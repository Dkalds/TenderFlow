"use client";

/** Qué ha pasado con un expediente concreto (`/admin/expedientes/{id}`). */

import { useQuery } from "@tanstack/react-query";
import { fetchWithAuth } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { adminKeys } from "@/lib/query-keys";

export type Diagnostico = Schemas["DiagnosticoExpediente"];

/** Sin `id` no pide nada: es una búsqueda, no una lista. */
export function useDiagnosticoExpediente(id: string) {
  return useQuery({
    queryKey: adminKeys.expediente(id),
    queryFn: () => fetchWithAuth<Diagnostico>(`/api/v1/admin/expedientes/${encodeURIComponent(id)}`),
    enabled: id !== "",
    // El fallo (y el «no existe») se dice bajo el buscador: sin toast encima.
    meta: META_ERROR_EN_LINEA,
  });
}
