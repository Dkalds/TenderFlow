"use client";

import { useQuery } from "@tanstack/react-query";
import { fetchWithAuth } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { documentosKeys } from "@/lib/query-keys";

export type CambiosPliego = Schemas["CambiosPliego"];
export type ComparacionDocumento = Schemas["ComparacionDocumento"];
export type CambioClausula = Schemas["CambioClausula"];
export type CambioAnuncio = Schemas["CambioAnuncio"];
export type TramoClausula = Schemas["TramoClausula"];

/** Qué cambió en el pliego y en el anuncio desde que se publicó (CU-47). */
export function useCambiosPliego(licitacionId: string) {
  return useQuery({
    queryKey: documentosKeys.cambios(licitacionId),
    queryFn: () =>
      fetchWithAuth<CambiosPliego>(`/api/v1/licitaciones/${encodeURIComponent(licitacionId)}/cambios-pliego`),
    enabled: Boolean(licitacionId),
    // Solo cambia cuando la ingesta lee otra versión: unas horas.
    staleTime: 10 * 60 * 1000,
    meta: META_ERROR_EN_LINEA,
  });
}
