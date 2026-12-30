"use client";

import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { usePuntuacion } from "@/hooks/use-licitacion";
import { organizacionResuelta, useActiveOrganizationId } from "@/hooks/use-organization";
import { useTituloPestana } from "@/hooks/use-titulo-pestana";
import { fetchWithAuth } from "@/lib/api-client";
import { separarFormula } from "@/lib/formula-titulo";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { analyticsKeys, licitacionKeys, licitacionesKeys } from "@/lib/query-keys";
import type { LicitacionesCursorPage } from "@/lib/api-types";
import { conPuntuacion, type LicitacionDetail } from "@/lib/licitacion-detail";
import { truncate } from "@/lib/utils";
import {
  conTotalConocido,
  conjuntoDelListado,
  pageIdsOf,
  parametrosScoring,
  type ScoringItem,
  type ScoringResponse,
  type TotalConocido,
} from "./detalle-table-model";

/**
 * Las tres consultas de /detalle, en un sitio.
 *
 * Son las únicas puertas a la API de esta pantalla (invariante §3.8): listado
 * paginado, scoring alineado a la página visible y ficha del expediente
 * abierto. Ninguna de las tres deriva analítica en cliente — el score y su
 * desglose vienen calculados de servidor (ADR-014).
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
  detailData: LicitacionDetail | undefined;
  /** Fallo de la ficha abierta: la ficha completa lo dice en vez de quedarse cargando. */
  detailError: unknown;
  refetchDetail: () => void;
}

export function useDetalleQueries({
  queryParams,
  detailId,
  errorDetalleEnLinea = false,
}: {
  queryParams: Record<string, string>;
  detailId: string | null;
  /** La ficha completa está en pantalla y dice ella misma si la ficha falla. */
  errorDetalleEnLinea?: boolean;
}): DetalleQueries {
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
    queryKey: analyticsKeys.scoringBatch(organizationId, pageIds),
    queryFn: ({ signal }) =>
      fetchWithAuth<ScoringResponse>(`/api/v1/analytics/scoring?${parametrosScoring(pageIds, organizationId)}`, {
        signal,
      }),
    enabled: pageIds.length > 0 && organizacionResuelta(organizationId),
    staleTime: 5 * 60_000,
    // Mismo criterio que `useRadar`: mantener el score previo al paginar, pero
    // sólo dentro de la misma organización (posición 1 de `scoringBatch`).
    placeholderData: (previous, previousQuery) =>
      previousQuery?.queryKey[1] === organizationId ? previous : undefined,
  });

  const {
    data: detailData,
    error: detailError,
    refetch: refetchDetail,
  } = useQuery({
    queryKey: licitacionKeys.detail(detailId ?? ""),
    queryFn: ({ signal }) =>
      fetchWithAuth<LicitacionDetail>(`/api/v1/licitaciones/${encodeURIComponent(detailId!)}`, { signal }),
    enabled: !!detailId,
    // La ficha completa pinta el fallo en línea, y entonces sin toast encima.
    // El inspector no tiene dónde pintarlo: ahí se queda el toast.
    meta: errorDetalleEnLinea ? META_ERROR_EN_LINEA : undefined,
  });

  return {
    data: pagina,
    isLoading,
    isFetching,
    isPlaceholderData,
    error,
    refetch,
    scoring,
    detailData,
    detailError,
    refetchDetail: () => void refetchDetail(),
  };
}

/** Un título publicado puede pasar de 300 caracteres, y el expediente va detrás. */
const LARGO_TITULO_PESTANA = 60;

/** «Mantenimiento de la plataforma… · 2026/0410», sin la fórmula administrativa del título. */
export function tituloDePestana(ficha: LicitacionDetail): string {
  const expediente = ficha.expediente ?? ficha.id_externo;
  if (!ficha.titulo) return expediente;
  return `${truncate(separarFormula(ficha.titulo).resto, LARGO_TITULO_PESTANA)} · ${expediente}`;
}

/**
 * La ficha abierta con su puntuación, y su nombre en la pestaña del navegador.
 *
 * El score sale de la página de la tabla si la fila está en ella: es el que se
 * acaba de leer ahí. La que llega por un enlace no suele estar, y entonces se
 * pide el suyo, sin que la ficha lo espere.
 */
export function useFichaAbierta(
  detailId: string | null,
  { data, isLoading, scoring, detailData }: DetalleQueries,
  scoreMap: Map<string, ScoringItem>,
): LicitacionDetail | null {
  const enPagina = data?.items?.some((fila) => fila.id_externo === detailId) ?? false;
  const suelta = usePuntuacion(isLoading || enPagina ? null : detailId).data;
  useTituloPestana(detailData && tituloDePestana(detailData));
  return useMemo<LicitacionDetail | null>(() => {
    if (!detailData) return null;
    return enPagina
      ? conPuntuacion(detailData, scoreMap.get(detailData.id_externo), scoring?.signals)
      : conPuntuacion(detailData, suelta?.puntuada, suelta?.signals);
  }, [detailData, enPagina, scoreMap, scoring, suelta]);
}
