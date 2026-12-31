"use client";

/**
 * Datos de la nube de publicaciones de Tendencias.
 *
 * Pide el timeline con `muestra=true`, que reparte las 1.000 filas por toda la
 * ventana en vez de devolver las 1.000 más recientes: sin eso, la nube cubría
 * 48 horas de un periodo de 30 días.
 *
 * Aquí no se agrega nada (ADR-014): los items se traducen a coordenadas y la
 * leyenda lee los colores de los puntos que se dibujan.
 */

import { useMemo } from "react";

import { useFilteredQuery } from "@/hooks/use-filtered-query";
import type { Schemas } from "@/lib/api-types";
import { getEstadoChartColor } from "@/lib/chart-colors";
import { useFilters } from "@/lib/filters";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { diaISOEnDias, formatFechaExpediente } from "@/lib/utils";

/** Con años de histórico, 1.000 puntos no dejan ver nada: sin fecha de inicio en el ámbito, el último mes hasta la de fin. */
const VENTANA_DIAS = 30;

export interface PuntoDispersion {
  x: number;
  y: number;
  id: string;
  titulo: string;
  estado: string;
  fill: string;
}

/** «desde el 27 jul 2026» / «entre el 1 jul 2026 y el 31 jul 2026». */
function ventanaLabel(desde: string, hasta: string | null): string {
  return hasta
    ? `entre el ${formatFechaExpediente(desde)} y el ${formatFechaExpediente(hasta)}`
    : `desde el ${formatFechaExpediente(desde)}`;
}

/** Un eje logarítmico no admite el cero: sin importe declarado no hay punto, y el pie dice cuántos faltan. */
function puntosDe(items: Schemas["TimelineScatterItem"][]): PuntoDispersion[] {
  return items
    .filter((item) => (item.importe ?? 0) > 0)
    .map((item) => ({
      x: new Date(item.fecha_publicacion ?? "").getTime(),
      y: item.importe as number,
      id: item.id_externo,
      titulo: item.titulo ?? "",
      estado: item.estado ?? "",
      fill: getEstadoChartColor(item.estado),
    }));
}

/** Estados presentes en la nube, en orden de aparición, con su color. */
function leyendaDe(puntos: PuntoDispersion[]): [string, string][] {
  const vistos = new Map<string, string>();
  for (const punto of puntos) {
    if (punto.estado && !vistos.has(punto.estado)) vistos.set(punto.estado, punto.fill);
  }
  return [...vistos.entries()];
}

export function useDispersion() {
  const { rango } = useFilters();
  const desde =
    rango.desde ?? diaISOEnDias(-VENTANA_DIAS, rango.hasta ? Date.parse(`${rango.hasta}T12:00:00Z`) : undefined);

  const { data, isLoading, error, refetch } = useFilteredQuery(
    ["analytics", "resumen", "timeline", "muestra", desde],
    "/api/v1/analytics/resumen/timeline",
    // El error lo pinta el panel en línea (PanelError): sin toast además.
    { staleTime: 5 * 60 * 1000, meta: META_ERROR_EN_LINEA },
    { fecha_desde: desde, muestra: "true" },
  );

  const puntos = useMemo(() => puntosDe(data?.items ?? []), [data]);
  const leyenda = useMemo(() => leyendaDe(puntos), [puntos]);

  return {
    /** `fecha_hasta` viaja con el ámbito; aquí solo hace falta para nombrar la ventana. */
    ventana: ventanaLabel(desde, rango.hasta),
    puntos,
    leyenda,
    /** Publicaciones de la muestra que no declaran importe. */
    sinImporte: (data?.items?.length ?? 0) - puntos.length,
    muestreado: data?.muestreado ?? false,
    /** Publicaciones de la ventana según el endpoint: el denominador del pie. */
    total: data?.total ?? 0,
    isLoading,
    error,
    refetch: () => void refetch(),
  };
}
