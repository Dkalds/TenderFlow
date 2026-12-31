"use client";

/**
 * Licitaciones nuevas por fuente y día (`GET /admin/altas`). Ruta de
 * administrador: quien la pinta solo se monta para administradores.
 */

import { useQuery } from "@tanstack/react-query";
import { apiGet } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { adminKeys } from "@/lib/query-keys";

export type AltasFuente = Schemas["AltasFuente"];

export function useAltas() {
  return useQuery({
    queryKey: adminKeys.altas,
    queryFn: () => apiGet("/api/v1/admin/altas"),
    // La API guarda la cuenta 15 minutos: pedirla antes trae lo mismo.
    staleTime: 15 * 60_000,
    // El fallo lo dice el panel: sin toast encima.
    meta: META_ERROR_EN_LINEA,
  });
}
