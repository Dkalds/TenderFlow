"use client";

import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { usePuntuacion } from "@/hooks/use-licitacion";
import { useTituloPestana } from "@/hooks/use-titulo-pestana";
import { fetchWithAuth } from "@/lib/api-client";
import { separarFormula } from "@/lib/formula-titulo";
import { conPuntuacion, type LicitacionDetail } from "@/lib/licitacion-detail";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { licitacionKeys } from "@/lib/query-keys";
import { truncate } from "@/lib/utils";
import type { ScoringItem, ScoringResponse } from "./detalle-table-model";

/** Un título publicado puede pasar de 300 caracteres, y el expediente va detrás. */
const LARGO_TITULO_PESTANA = 60;

/** «Mantenimiento de la plataforma… · 2026/0410», sin la fórmula administrativa del título. */
export function tituloDePestana(ficha: LicitacionDetail): string {
  const expediente = ficha.expediente ?? ficha.id_externo;
  if (!ficha.titulo) return expediente;
  return `${truncate(separarFormula(ficha.titulo).resto, LARGO_TITULO_PESTANA)} · ${expediente}`;
}

export interface FichaAbierta {
  licitacion: LicitacionDetail | null;
  /** Fallo de la ficha: la completa lo dice en vez de quedarse cargando. */
  error: unknown;
  reintentar: () => void;
}

/**
 * La ficha abierta con su puntuación, y su nombre en la pestaña del navegador.
 *
 * El score sale de la página de la tabla si la fila está en ella (`enPagina`): es el que
 * se acaba de leer ahí. Si no, se pide el suyo, sin que la ficha lo espere. Mientras la
 * página carga (`esperar`) no se sabe cuál de los dos toca.
 */
export function useFichaAbierta(
  detailId: string | null,
  {
    errorEnLinea,
    enPagina = null,
    signals,
    esperar = false,
  }: {
    /** La ficha completa está en pantalla y dice ella misma si la ficha falla. */
    errorEnLinea: boolean;
    enPagina?: Map<string, ScoringItem> | null;
    signals?: ScoringResponse["signals"];
    esperar?: boolean;
  },
): FichaAbierta {
  const { data, error, refetch } = useQuery({
    queryKey: licitacionKeys.detail(detailId ?? ""),
    queryFn: ({ signal }) =>
      fetchWithAuth<LicitacionDetail>(`/api/v1/licitaciones/${encodeURIComponent(detailId!)}`, { signal }),
    enabled: !!detailId,
    // La ficha completa pinta el fallo en línea, y entonces sin toast encima.
    // El inspector no tiene dónde pintarlo: ahí se queda el toast.
    meta: errorEnLinea ? META_ERROR_EN_LINEA : undefined,
  });
  const suelta = usePuntuacion(esperar || enPagina ? null : detailId).data;
  useTituloPestana(data && tituloDePestana(data));
  const licitacion = useMemo<LicitacionDetail | null>(() => {
    if (!data) return null;
    return enPagina
      ? conPuntuacion(data, enPagina.get(data.id_externo), signals)
      : conPuntuacion(data, suelta?.puntuada, suelta?.signals);
  }, [data, enPagina, signals, suelta]);
  return { licitacion, error, reintentar: () => void refetch() };
}
