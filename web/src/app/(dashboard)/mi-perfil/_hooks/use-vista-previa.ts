"use client";

/**
 * Lo que saldría con el perfil que hay en pantalla, guardado o no.
 *
 * Pregunta a la API qué es para ti y en qué orden (`POST /me/profile/preview`):
 * lo calcula quien tiene el universo entero, no esta página. Va con retraso
 * respecto a lo que se toca —un arrastre del deslizador son decenas de valores
 * intermedios que nadie quiere puntuar— y conserva la respuesta anterior
 * mientras llega la nueva, para que la pantalla no parpadee en cada ajuste.
 */

import { useEffect, useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { fetchWithAuth } from "@/lib/api-client";
import type { ScoringPreview } from "@/lib/api-types";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { perfilKeys } from "@/lib/query-keys";
import type { CuerpoPerfil } from "./use-perfil-scoring";

/** Espera tras el último cambio antes de pedir la vista previa. */
export const RETRASO_VISTA_PREVIA_MS = 600;

/** Las que caben en «Lo primero de tu Radar». */
const PRIMERAS = 7;

export function useVistaPrevia(cuerpo: CuerpoPerfil, { enabled }: { enabled: boolean }) {
  // `visibility` no cambia el orden: fuera de la clave, para que compartir o
  // dejar de compartir no cueste una petición.
  const pedido = JSON.stringify({ ...cuerpo, visibility: undefined });
  // `null` hasta que el formulario lleva quieto el retraso entero. La primera
  // petición también espera: al terminar de cargar, el formulario tarda un
  // render en recibir el perfil guardado, y pedir ya puntuaría los valores
  // por defecto para tirarlos un instante después.
  const [asentado, setAsentado] = useState<string | null>(null);

  useEffect(() => {
    if (!enabled) return;
    const espera = setTimeout(() => setAsentado(pedido), RETRASO_VISTA_PREVIA_MS);
    return () => clearTimeout(espera);
  }, [enabled, pedido]);

  const consulta = useQuery({
    queryKey: perfilKeys.preview(cuerpo.organization_id, asentado ?? ""),
    queryFn: ({ signal }) =>
      fetchWithAuth<ScoringPreview>(`/api/v1/me/profile/preview?limit=${PRIMERAS}`, {
        method: "POST",
        body: asentado,
        signal,
      }),
    enabled: enabled && asentado != null,
    placeholderData: keepPreviousData,
    staleTime: 60_000,
    retry: false,
    meta: META_ERROR_EN_LINEA,
  });

  return {
    data: consulta.data,
    error: consulta.error,
    refetch: () => void consulta.refetch(),
    /** El perfil con el que se pidió: la ficha de una licitación pregunta por el mismo. */
    cuerpo: asentado,
    /** Todavía no hay ninguna respuesta que enseñar. */
    cargando: enabled && consulta.data === undefined && consulta.error == null,
    /** Lo que se enseña ya no corresponde a lo que hay en pantalla. */
    desfasada: enabled && consulta.data !== undefined && (asentado !== pedido || consulta.isFetching),
  };
}

export type VistaPrevia = ReturnType<typeof useVistaPrevia>;
