"use client";

/**
 * Votos sobre las respuestas del asistente: cuántas ayudaron, por modo, y las
 * preguntas con más votos en contra (`/feedback/asistente/*`).
 *
 * Las dos lecturas van juntas porque una sin la otra engaña: el recuento dice
 * que algo falla y la lista, qué. Si una cae, el panel entero dice que cayó.
 */

import { useQuery } from "@tanstack/react-query";
import { apiGet } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { adminKeys } from "@/lib/query-keys";

/** Preguntas peor valoradas que se enseñan. */
const PEORES = 5;

export interface VotosAsistente {
  modos: Schemas["AsistenteModoStats"][];
  peores: Schemas["AsistentePeorPregunta"][];
}

export function useVotosAsistente(dias: number) {
  return useQuery<VotosAsistente>({
    queryKey: adminKeys.votosAsistente(dias),
    queryFn: async () => {
      const [resumen, peores] = await Promise.all([
        apiGet("/api/v1/feedback/asistente/resumen", { params: { query: { dias } } }) as Promise<
          Schemas["AsistenteFeedbackResumen"]
        >,
        apiGet("/api/v1/feedback/asistente/peores", { params: { query: { dias, limit: PEORES } } }) as Promise<
          Schemas["AsistentePeorPregunta"][]
        >,
      ]);
      return { modos: resumen.modos, peores };
    },
    meta: META_ERROR_EN_LINEA,
  });
}
