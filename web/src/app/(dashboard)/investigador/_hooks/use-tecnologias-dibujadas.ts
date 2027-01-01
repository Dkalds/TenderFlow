"use client";

/** Las tecnologías con más licitaciones, de menos a más. Sin el ámbito de la barra: las preguntas no lo aplican. */

import { useQuery } from "@tanstack/react-query";
import { apiGet } from "@/lib/api-client";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { investigadorKeys } from "@/lib/query-keys";

/** Las que caben con su nombre debajo. */
const MAX = 12;

export interface TecnologiaDibujada {
  nombre: string;
  contratos: number;
}

export function useTecnologiasDibujadas() {
  return useQuery({
    queryKey: investigadorKeys.tecnologias,
    queryFn: ({ signal }) => apiGet("/api/v1/analytics/tecnologias", { signal }),
    select: ({ tecnologias = [] }): TecnologiaDibujada[] =>
      tecnologias
        .map(({ tecnologia, count }) => ({ nombre: tecnologia, contratos: count }))
        .filter((t) => t.contratos > 0)
        .sort((a, b) => b.contratos - a.contratos)
        .slice(0, MAX)
        .reverse(),
    staleTime: 60 * 60_000,
    refetchOnWindowFocus: false,
    retry: false,
    // Sin el dibujo, la caja sigue sirviendo.
    meta: META_ERROR_EN_LINEA,
  });
}
