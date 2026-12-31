"use client";

import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { organizacionResuelta, useActiveOrganizationId } from "@/hooks/use-organization";
import { fetchWithAuth } from "@/lib/api-client";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { licitacionesKeys, radarKeys } from "@/lib/query-keys";
import type { LicitacionesCursorPage } from "@/lib/api-types";
import {
  conTotalConocido,
  conjuntoDelListado,
  pageIdsOf,
  parametrosScoring,
  type ScoringResponse,
  type TotalConocido,
} from "./detalle-table-model";

/**
 * Las dos consultas del histórico de /detalle: el listado paginado y el scoring
 * alineado a la página visible. Ninguna deriva analítica en cliente: el score y su
 * desglose vienen calculados de servidor (ADR-014). La ficha abierta va aparte
 * (`use-ficha-abierta.ts`), que la comparte con la lista en plazo.
 */

/**
 * Página del listado por cursor (`GET /licitaciones/cursor`). Sustituye al
 * listado por offset, que se retira (RFC 2026-09-06): mismos filtros y mismos
 * órdenes, `next_cursor` en vez de `offset` y `total` porque la primera página
 * pide `with_total`.
 */
export type LicitacionesResponse = LicitacionesCursorPage;

export interface DetalleQueries {
  /**
   * La página visible. Su `total` es el de la primera página de su conjunto de
   * filtros y orden, aunque ésta no lo haya pedido (ver `buildQueryParams`).
   */
  data: LicitacionesResponse | undefined;
  isLoading: boolean;
  isFetching: boolean;
  /**
   * `true` mientras se enseña la página anterior (`placeholderData`) y la
   * pedida no ha llegado. El `next_cursor` de ese dato es de la página
   * anterior: no se puede apuntar como el de la actual.
   */
  isPlaceholderData: boolean;
  error: unknown;
  refetch: () => void;
  scoring: ScoringResponse | undefined;
}

export function useDetalleQueries({ queryParams }: { queryParams: Record<string, string> }): DetalleQueries {
  const organizationId = useActiveOrganizationId();
  const { data, isLoading, error, isFetching, isPlaceholderData, refetch } = useQuery({
    queryKey: licitacionesKeys.list(queryParams),
    queryFn: ({ signal }) =>
      fetchWithAuth<LicitacionesResponse>(`/api/v1/licitaciones/cursor?${new URLSearchParams(queryParams)}`, {
        signal,
      }),
    staleTime: 30_000,
    placeholderData: (previous) => previous,
    // La tabla pinta el fallo en su sitio (`PanelError`): sin toast encima.
    meta: META_ERROR_EN_LINEA,
    retry: 2,
    retryDelay: (attempt) => Math.min(1000 * 2 ** attempt, 10000),
  });

  // Sólo la primera página trae `total`; se recuerda por conjunto para el «de
  // N» de las siguientes. Ajuste durante el render, el patrón que React
  // documenta para derivar estado de lo recibido: no pinta un pie sin total
  // para corregirlo después. Nunca desde datos de relleno, que pueden ser de
  // otro conjunto.
  const conjunto = conjuntoDelListado(queryParams);
  const [conocido, setConocido] = useState<TotalConocido | null>(null);
  const totalRecibido = isPlaceholderData ? null : data?.total;
  if (totalRecibido != null && (conocido?.conjunto !== conjunto || conocido.total !== totalRecibido)) {
    setConocido({ conjunto, total: totalRecibido });
  }
  const pagina = useMemo(
    () => conTotalConocido(data, conjunto, conocido, isPlaceholderData),
    [data, conjunto, conocido, isPlaceholderData],
  );

  // Scoring alineado a la página: se pide el score exacto de las filas visibles
  // (sus id_externo), no un top-500 global disjunto del orden y del filtro.
  //
  // Va detrás del listado y no en paralelo porque depende de él: el modo
  // alineado de `GET /analytics/scoring` sólo acepta `ids`, no los filtros ni
  // el cursor del listado, y sin ellos lo único que ofrece es un top-N por
  // score, que no es esta página ni este orden.
  const pageIds = useMemo(() => pageIdsOf(data?.items), [data]);

  const { data: scoring } = useQuery({
    // Con la organización activa, como el Radar: sin ella el backend puntúa con
    // el perfil de la personal y la misma fila salía con otra banda aquí.
    queryKey: radarKeys.scoringBatch(organizationId, pageIds),
    queryFn: ({ signal }) =>
      fetchWithAuth<ScoringResponse>(`/api/v1/analytics/scoring?${parametrosScoring(pageIds, organizationId)}`, {
        signal,
      }),
    enabled: pageIds.length > 0 && organizacionResuelta(organizationId),
    staleTime: 5 * 60_000,
    // Mismo criterio que `useRadar`: mantener el score previo al paginar, pero
    // sólo dentro de la misma organización (posición 2 de `scoringBatch`).
    placeholderData: (previous, previousQuery) =>
      previousQuery?.queryKey[2] === organizationId ? previous : undefined,
  });

  return { data: pagina, isLoading, isFetching, isPlaceholderData, error, refetch, scoring };
}
