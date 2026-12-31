"use client";

/**
 * Correos enviados, fallidos y en espera (`GET /admin/correos`). Ruta de
 * administrador: quien la pinta solo se monta para administradores.
 */

import { useQuery } from "@tanstack/react-query";
import { apiGet } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { adminKeys } from "@/lib/query-keys";

export type CorreosResumen = Schemas["CorreosResumen"];
export type ColaDeCorreo = Schemas["ColaDeCorreoOut"];

export function useCorreos() {
  return useQuery({
    queryKey: adminKeys.correos,
    queryFn: () => apiGet("/api/v1/admin/correos"),
    staleTime: 60_000,
    // El fallo lo dice el panel: sin toast encima.
    meta: META_ERROR_EN_LINEA,
  });
}
