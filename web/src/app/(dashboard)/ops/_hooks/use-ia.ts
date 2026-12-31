"use client";

/** Gasto de la IA, sus topes y el modelo de cada tarea (`GET /admin/ia`). */

import { useQuery } from "@tanstack/react-query";
import { apiGet } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { adminKeys } from "@/lib/query-keys";

export type GastoDeVentana = Schemas["GastoDeVentana"];
export type GastoDeCuenta = Schemas["GastoDeCuenta"];
export type ModeloDeTarea = Schemas["ModeloDeTarea"];

export function useIa() {
  return useQuery({
    queryKey: adminKeys.ia,
    queryFn: () => apiGet("/api/v1/admin/ia"),
    staleTime: 60_000,
    refetchInterval: 5 * 60_000,
    // El fallo lo dice el panel: sin toast encima.
    meta: META_ERROR_EN_LINEA,
  });
}
