"use client";

import * as React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, apiMutate, fetchWithAuth } from "@/lib/api-client";
import type {
  CertificationRequirement,
  DeadlineFact,
  DocumentosResult,
  EvidenceRef,
  FactItem,
  FactSheetExtractionState,
  LotFact,
  MonetaryFact,
  ServiceLevelFact,
  TeamRequirement,
  TenderFactSheet,
  TenderFactSheetRecord,
  WeightedCriterion,
} from "@/lib/api-types";
import { documentosKeys, fichaKeys, licitacionKeys, pursuitKeys, simuladorKeys } from "@/lib/query-keys";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";

/**
 * Tipos derivados del esquema OpenAPI, no escritos a mano.
 *
 * Los que había aquí divergían del contrato en tres formas a la vez: declaraban
 * como obligatorios campos que la API marca opcionales, aplanaban en un único
 * `FactItem` lo que el backend tipa por familia (`WeightedCriterion`,
 * `MonetaryFact`, `TeamRequirement`, `DeadlineFact`) y omitían `technologies`
 * por completo. Es exactamente el fallo que `api-types.ts` documenta: un tipo
 * a mano compila aunque la API nunca envíe ese campo.
 */
export type { EvidenceRef, TenderFactSheet, TenderFactSheetRecord };

export type FactSheetStatus = TenderFactSheetRecord["status"];

/**
 * Cualquier hecho de la ficha, sea de la familia que sea.
 *
 * Lo que comparten todas es `description`, `confidence` y `evidence`; el resto
 * de campos (`weight_pct`, `amount_eur`, `minimum_years`…) pertenece a una
 * familia concreta y hay que comprobarlo antes de leerlo.
 */
export type AnyFact =
  | FactItem
  | WeightedCriterion
  | MonetaryFact
  | TeamRequirement
  | DeadlineFact
  | LotFact
  | CertificationRequirement
  | ServiceLevelFact;

export function useTenderFactSheet(licitacionId: string | null) {
  return useQuery({
    queryKey: fichaKeys.detail(licitacionId ?? ""),
    queryFn: () =>
      fetchWithAuth<TenderFactSheetRecord>(`/api/v1/licitaciones/${encodeURIComponent(licitacionId!)}/ficha-pliego`),
    enabled: Boolean(licitacionId),
    // A missing sheet is expected before the first explicit extraction, not an
    // application error.  The component renders that state as an actionable CTA.
    retry: (attempt, error) => !sinExtraer(error) && attempt < 2,
    // El 404 ya es la respuesta. Si volviera a pedirse al montar, el botón que
    // sale con él la repetiría, desaparecería mientras carga, y así sin fin. Pero
    // caduca: la extracción puede haber terminado con la persona en otra pantalla.
    retryOnMount: ({ state }) => !sinExtraer(state.error) || Date.now() - state.errorUpdatedAt > CADUCA_SIN_EXTRAER_MS,
    meta: META_ERROR_EN_LINEA,
  });
}

const CADUCA_SIN_EXTRAER_MS = 60_000;

/** Un 404 no es un fallo: nadie ha extraído todavía el pliego de esa licitación. */
export function sinExtraer(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404;
}

/**
 * Metadatos de los documentos de la licitación, para resolver
 * `documento_id → filename/uri` en las citas de la ficha. Comparte queryKey con
 * `DocumentosBlock`, así que abrir la pestaña Documentos no repite la petición.
 */
export function useFactSheetDocumentos(licitacionId: string) {
  return useQuery({
    queryKey: documentosKeys.byLicitacion(licitacionId),
    queryFn: () =>
      fetchWithAuth<DocumentosResult>(`/api/v1/licitaciones/${encodeURIComponent(licitacionId)}/documentos`),
    enabled: Boolean(licitacionId),
    staleTime: 5 * 60 * 1000,
  });
}

/**
 * Extracción en background (`extract-async` + polling de `/estado`).
 *
 * Descargar hasta 8 PDFs y esperar al LLM son minutos: el POST devuelve 202 al
 * momento, el estado se sondea cada pocos segundos y, al terminar, se refresca
 * la ficha.
 */
export function useTenderFactSheetExtraction(licitacionId: string) {
  const queryClient = useQueryClient();

  const estado = useQuery({
    queryKey: fichaKeys.estado(licitacionId),
    queryFn: () =>
      fetchWithAuth<FactSheetExtractionState>(
        `/api/v1/licitaciones/${encodeURIComponent(licitacionId)}/ficha-pliego/estado`,
      ),
    enabled: Boolean(licitacionId),
    // Sondeo solo mientras hay trabajo en curso; parado, es una lectura única.
    refetchInterval: (query) => (query.state.data?.running ? 2500 : false),
  });

  const running = estado.data?.running === true;

  // Transición running → parado: la ficha (nueva o failed) ya está persistida.
  // El kit y el contraste de la oportunidad salen de ella: sin esto seguían
  // diciendo «sin ficha» en el Resumen hasta recargar. El «¿Cumplo?» y el
  // simulador del expediente también salen de ella, y con 5 min de `staleTime`.
  const wasRunning = React.useRef(false);
  React.useEffect(() => {
    if (wasRunning.current && !running) {
      // `all`: un 404 guardado no se repite al montar, así que se repite ya aunque nadie la mire.
      void queryClient.invalidateQueries({ queryKey: fichaKeys.detail(licitacionId), refetchType: "all" });
      void queryClient.invalidateQueries({ queryKey: pursuitKeys.kitTodos });
      void queryClient.invalidateQueries({ queryKey: pursuitKeys.preguntasTodas });
      void queryClient.invalidateQueries({ queryKey: pursuitKeys.checklistTodos });
      void queryClient.invalidateQueries({ queryKey: licitacionKeys.checklist(licitacionId) });
      void queryClient.invalidateQueries({ queryKey: [...simuladorKeys.all, licitacionId] });
    }
    wasRunning.current = running;
  }, [running, licitacionId, queryClient]);

  const start = useMutation({
    meta: { errorTitle: "No se pudo lanzar la extracción de la ficha" },
    mutationFn: () =>
      apiMutate<FactSheetExtractionState>(
        "POST",
        `/api/v1/licitaciones/${encodeURIComponent(licitacionId)}/ficha-pliego/extract-async`,
      ),
    onSuccess: (state) => queryClient.setQueryData(fichaKeys.estado(licitacionId), state),
  });

  return {
    start: () => start.mutateAsync(),
    isStarting: start.isPending,
    running,
    etapa: estado.data?.etapa ?? null,
    etapaDetalle: estado.data?.etapa_detalle ?? null,
  };
}
