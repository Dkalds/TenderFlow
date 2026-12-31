"use client";

import { useMemo } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { fetchWithAuth } from "@/lib/api-client";
import type { LicitacionesCursorPage } from "@/lib/api-types";
import { useFilterParams } from "@/lib/filters";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { licitacionesKeys } from "@/lib/query-keys";

/** Lo que la agenda filtra ella sola, y lo que en ella no cambia nada. */
const DE_LA_AGENDA = ["tecnologia", "ccaa", "solo_abiertas"];

/** Los que admite la ruta en una petición. */
const TOPE = 50;

/**
 * Cuáles de las licitaciones del equipo caen en el ámbito. La agenda no filtra por
 * provincia, importe, texto…, y sin preguntarlo el titular daría por tuya una que
 * el mapa no cuenta. Si la agenda ya lo aplica todo, no se pregunta.
 *
 * shortcut: solo las 50 primeras de la lista, hasta que un equipo tenga más oportunidades en plazo.
 */
export function useEnAmbito(ids: readonly string[]) {
  const ambito = useFilterParams();
  const params = new URLSearchParams({ ...ambito, limit: String(TOPE) });
  for (const id of ids.slice(0, TOPE)) params.append("ids", id);
  const consulta = params.toString();
  const enabled = ids.length > 0 && Object.keys(ambito).some((clave) => !DE_LA_AGENDA.includes(clave));

  const { data, error, isPending, isPlaceholderData, refetch } = useQuery<LicitacionesCursorPage>({
    queryKey: licitacionesKeys.enAmbito(consulta),
    queryFn: ({ signal }) =>
      fetchWithAuth<LicitacionesCursorPage>(`/api/v1/licitaciones/cursor?${consulta}`, { signal }),
    staleTime: 2 * 60 * 1000,
    placeholderData: keepPreviousData,
    enabled,
    // El titular ya dice que falta lo tuyo: sin toast encima.
    meta: META_ERROR_EN_LINEA,
  });
  return {
    /** Con `null` caen todas. */
    dentro: useMemo(() => (enabled ? new Set(data?.items.map((item) => item.id_externo)) : null), [enabled, data]),
    isPending: enabled && isPending,
    isPlaceholderData: enabled && isPlaceholderData,
    error: enabled && !data ? error : null,
    refetch,
  };
}
