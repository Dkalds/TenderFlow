"use client";

/** `/api/v1/investigador/criba`: lo que se dibuja de una respuesta. Si falla, la respuesta se ve sin su dibujo. */

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { fetchWithAuth } from "@/lib/api-client";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { investigadorKeys } from "@/lib/query-keys";
import type { Criba } from "../_lib/criba";
import { compactar } from "../_lib/ficha";
import { peticionDeCriba } from "../_lib/pasos";
import type { Respuesta } from "./use-preguntas";

export interface EstadoCriba {
  criba: Criba | null;
  /** Es la de esta respuesta; si no, la de antes mientras llega. */
  actual: boolean;
  /** No hay nada que dibujar todavía, pero lo habrá. */
  esperando: boolean;
}

export function useCriba(respuesta: Respuesta | null): EstadoCriba {
  const peticion =
    respuesta?.salida === "resultado" && respuesta.ficha
      ? peticionDeCriba(compactar(respuesta.ficha), respuesta.total)
      : null;
  const consulta = useQuery({
    queryKey: investigadorKeys.criba(peticion),
    queryFn: ({ signal }) =>
      fetchWithAuth<Criba>("/api/v1/investigador/criba", { method: "POST", body: JSON.stringify(peticion), signal }),
    // Sin ficha que dibujar ni filtros que contar, la respuesta sería vacía.
    enabled: peticion !== null && (peticion.ficha !== null || peticion.pasos.length > 0),
    placeholderData: keepPreviousData,
    staleTime: 5 * 60_000,
    gcTime: 15 * 60_000,
    refetchOnWindowFocus: false,
    retry: false,
    meta: META_ERROR_EN_LINEA,
  });
  return {
    criba: consulta.data ?? null,
    actual: !consulta.isPlaceholderData,
    esperando: consulta.isLoading,
  };
}
