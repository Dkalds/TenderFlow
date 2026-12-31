"use client";

/**
 * Estado y series de la vista Tendencias CPV.
 *
 * La selección de CPVs tiene dos capas a propósito: `selectedCpvs` es lo que ha
 * tocado el usuario y `effectiveCpvs` lo que se pinta. Mientras nadie toca
 * nada, la segunda cae en los tres CPVs con más peso — sin ese arranque el
 * gráfico se abriría vacío y parecería roto.
 *
 * Las series llegan ya agregadas por periodo desde el backend; aquí sólo se
 * giran de «una serie por CPV» a «una fila por periodo», que es la forma que
 * come el `LineChart` (ADR-014: no se deriva ningún total nuevo).
 */

import { useMemo, useState } from "react";

import { useFilteredQuery } from "@/hooks/use-filtered-query";
import { urlApi } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";

import { splitForecastSeries, type ForecastRow } from "./forecast-series";

// Las formas salen del esquema generado (`useFilteredQuery` las deriva de la ruta).
export type CpvSeries = Schemas["CpvSeries"];

/**
 * Fila del gráfico multilínea: la clave `period` más una clave por CPV
 * seleccionado (el código CPV es el `dataKey` de su línea).
 */
export type CpvChartRow = Record<string, number | string>;

/** Fila de la tabla Top CPVs, con el puesto ya resuelto. */
export interface CpvTableRow {
  rank: number;
  cpv: string;
  /** Vacío si la API no lo nombra. */
  label: string;
  count: number;
  importe: number;
  /** Su índice en `allCpvs` (el de su color); -1 si no tiene serie que pintar. */
  indice: number;
}

/** El nombre oficial del CPV; vacío si la API no lo conoce, que entonces repite el código en `label`. */
export function nombreCpv(serie: CpvSeries | undefined): string {
  return serie?.label && serie.label !== serie.cpv ? serie.label : "";
}

/** Lo que acepta `/forecast/volume?cpv=`: 8 dígitos y dígito de control opcional. */
export function esCpvPrevisible(cpv: string): boolean {
  return /^\d{8}(-\d)?$/.test(cpv);
}

/**
 * CPV efectivo de la previsión: el elegido si sigue entre las opciones, `null`
 * (global) si se eligió el mercado, y la primera opción mientras nadie elija.
 * Si el CPV elegido deja de estar pintado, se vuelve a la primera opción en vez
 * de seguir prediciendo una serie que ya no está en pantalla.
 */
export function resolverForecastCpv(elegido: string | null | undefined, opciones: string[]): string | null {
  if (elegido === null) return null;
  if (elegido !== undefined && opciones.includes(elegido)) return elegido;
  return opciones[0] ?? null;
}

export function useTendenciasCpvView() {
  const [selectedCpvs, setSelectedCpvs] = useState<Set<string>>(new Set());
  const [showForecast, setShowForecast] = useState(false);

  const {
    data: cpvData,
    isLoading,
    error,
    refetch,
  } = useFilteredQuery(
    ["analytics", "trends-cpv"],
    "/api/v1/analytics/trends-cpv",
    // El error lo pinta la vista en línea (PanelError): sin toast además.
    { staleTime: 5 * 60_000, meta: META_ERROR_EN_LINEA },
  );

  const topCpvs = useMemo(() => cpvData?.top_cpv_by_importe?.slice(0, 15) ?? [], [cpvData]);
  // La API da las series por código. Van por importe, como la tabla: el arranque
  // enseña los tres que más mueven, y el índice de aquí es el color del CPV en
  // las tres piezas.
  const allCpvs = useMemo(() => {
    const puesto = new Map(topCpvs.map((c, i) => [c.cpv, i]));
    const orden = (cpv: string) => puesto.get(cpv) ?? topCpvs.length;
    return [...(cpvData?.series_by_cpv ?? [])].sort((a, b) => orden(a.cpv) - orden(b.cpv));
  }, [cpvData, topCpvs]);

  const effectiveCpvs = useMemo(() => {
    if (selectedCpvs.size > 0) return selectedCpvs;
    return new Set(allCpvs.slice(0, 3).map((c) => c.cpv));
  }, [selectedCpvs, allCpvs]);

  // Previsión por CPV (RFC ux-tendencias-cpv #1). Se elige UNO de los CPV
  // pintados —o el mercado entero—: la previsión corresponde a esa serie y no
  // a la global que se superponía antes. Sólo son elegibles los códigos que la
  // API acepta (`forecastCpvOptions`); lo demás cae a la previsión global.
  const forecastCpvOptions = useMemo(
    () => allCpvs.filter((c) => effectiveCpvs.has(c.cpv) && esCpvPrevisible(c.cpv)),
    [allCpvs, effectiveCpvs],
  );
  const [forecastCpvElegido, setForecastCpv] = useState<string | null | undefined>(undefined);
  const forecastCpv = resolverForecastCpv(
    forecastCpvElegido,
    forecastCpvOptions.map((c) => c.cpv),
  );

  const { data: forecast, isLoading: forecastLoading } = useFilteredQuery(
    ["analytics", "forecast", "volume", forecastCpv ?? "global"],
    urlApi("/api/v1/analytics/forecast/volume", {}, { months_ahead: "6" }),
    { staleTime: 5 * 60_000, enabled: showForecast },
    forecastCpv ? { cpv: forecastCpv } : undefined,
  );

  const toggleCpv = (cpv: string) => {
    setSelectedCpvs((prev) => {
      const next = new Set(prev.size > 0 ? prev : effectiveCpvs);
      if (next.has(cpv)) next.delete(cpv);
      else next.add(cpv);
      return next;
    });
  };

  // Build merged chart data: period -> { period, cpv1, cpv2, ... }
  const chartData = useMemo<CpvChartRow[]>(() => {
    const selected = allCpvs.filter((c) => effectiveCpvs.has(c.cpv));
    if (selected.length === 0) return [];

    const periodMap = new Map<string, Record<string, number>>();
    for (const cpvSeries of selected) {
      for (const pt of cpvSeries.series ?? []) {
        if (!periodMap.has(pt.period)) periodMap.set(pt.period, {});
        periodMap.get(pt.period)![cpvSeries.cpv] = pt.importe;
      }
    }

    return Array.from(periodMap.entries())
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([period, vals]): CpvChartRow => ({ period, ...vals }));
  }, [allCpvs, effectiveCpvs]);

  const forecastData = useMemo<ForecastRow[]>(() => splitForecastSeries(forecast?.series), [forecast]);

  // CPV table data from real endpoint
  const cpvTableData = useMemo<CpvTableRow[]>(() => {
    return topCpvs.map((item, idx) => {
      const indice = allCpvs.findIndex((c) => c.cpv === item.cpv);
      return {
        rank: idx + 1,
        cpv: item.cpv,
        label: nombreCpv(allCpvs[indice]),
        count: item.count,
        importe: item.importe_total,
        indice,
      };
    });
  }, [topCpvs, allCpvs]);

  return {
    allCpvs,
    topCpvs,
    effectiveCpvs,
    toggleCpv,
    chartData,
    forecastData,
    forecastLoading,
    forecastCpv,
    forecastCpvRespuesta: forecast?.cpv ?? null,
    forecastCpvOptions,
    setForecastCpv,
    showForecast,
    setShowForecast,
    cpvTableData,
    isLoading,
    error,
    /** El «Reintentar» del error. */
    refetch: () => void refetch(),
  };
}
