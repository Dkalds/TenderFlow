"use client";

/**
 * Datos y series de la vista Tendencias.
 *
 * Las dos peticiones (serie mensual con su cruce Mes×Estado, y la previsión de
 * volumen) y todas las derivaciones viven aquí. Ninguna inventa analítica: el
 * backend entrega la serie ya agregada sobre el dataset completo y aquí sólo se
 * suma, se acumula y se compara contra los doce meses anteriores (ADR-014).
 *
 * El heatmap Mes×Estado es el cruce REAL que `/analytics/trends` sirve en
 * `heatmap` (`GROUP BY mes, estado`). Hasta el RFC ux-tendencias #1 se fabricaba
 * aquí como producto de marginales del overview y se rotulaba «Estimado»; aquí
 * sólo se gira de lista de celdas a matriz.
 */

import { useMemo, useState } from "react";

import { useFilteredQuery } from "@/hooks/use-filtered-query";
import { urlApi } from "@/lib/api-client";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import type { Schemas } from "@/lib/api-types";

import { splitForecastSeries, type ForecastRow } from "./forecast-series";

// Las formas salen del esquema generado (`useFilteredQuery` las deriva de la ruta).
export type WaterfallPoint = Schemas["WaterfallPoint"];
export type HistogramBin = Schemas["HistogramBin"];
/** Cruce real Mes×Estado: `row` = mes `YYYY-MM`, `col` = código de estado. */
export type HeatmapCellDto = Schemas["HeatmapCell"];

export type MesPico = Schemas["MesPico"];

/** Punto de la serie acumulada de importe. */
export interface CumulativePoint {
  period: string;
  importe_acumulado: number;
}

/** Matriz mes × estado del heatmap, con el máximo que fija la escala de color. */
export interface HeatmapMesEstado {
  estados: string[];
  meses: string[];
  /** `valores.get(\`${mes}|${estado}\`)`; ausente = 0 licitaciones. */
  valores: Map<string, number>;
  maxVal: number;
}

/**
 * Gira las celdas del backend a matriz. Los estados se ordenan por volumen
 * total (el más frecuente arriba) y los meses cronológicamente.
 */
export function heatmapFromCells(cells: HeatmapCellDto[] | undefined): HeatmapMesEstado | null {
  if (!cells || cells.length === 0) return null;
  const valores = new Map<string, number>();
  const porEstado = new Map<string, number>();
  const meses = new Set<string>();
  let maxVal = 0;
  for (const c of cells) {
    valores.set(`${c.row}|${c.col}`, c.value);
    porEstado.set(c.col, (porEstado.get(c.col) ?? 0) + c.value);
    meses.add(c.row);
    if (c.value > maxVal) maxVal = c.value;
  }
  const estados = Array.from(porEstado.entries())
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .map(([e]) => e);
  return { estados, meses: Array.from(meses).sort(), valores, maxVal };
}

/**
 * Enlace al listado de las licitaciones publicadas en un mes `YYYY-MM` (y, si
 * se da, en un estado). Los parámetros del enlace sustituyen a los del ámbito
 * en `useScopedHref`: el mes de la barra es la razón de existir del enlace.
 */
export function mesHref(mes: string, estado?: string): string {
  const [y, m] = mes.split("-").map(Number);
  const ultimo = new Date(Date.UTC(y, m, 0)).getUTCDate();
  const base = `/detalle?fecha_desde=${mes}-01&fecha_hasta=${mes}-${String(ultimo).padStart(2, "0")}`;
  return estado ? `${base}&estado=${encodeURIComponent(estado)}` : base;
}

export type ForecastMetric = "count" | "sum";

export function useTendenciasView() {
  const [forecastMetric, setForecastMetric] = useState<ForecastMetric>("count");

  const {
    data: trends,
    isLoading: trendsLoading,
    error: trendsError,
    refetch: refetchTrends,
  } = useFilteredQuery(
    ["analytics", "trends"],
    urlApi("/api/v1/analytics/trends", {}, { group_by: "month" }),
    // El error lo pinta la vista en línea (PanelError): sin toast además.
    { staleTime: 5 * 60_000, meta: META_ERROR_EN_LINEA },
  );

  const { data: forecast, isLoading: forecastLoading } = useFilteredQuery(
    ["analytics", "forecast", forecastMetric],
    urlApi("/api/v1/analytics/forecast/volume", {}, { months_ahead: "6", metric: forecastMetric }),
    { staleTime: 5 * 60_000 },
  );

  const isLoading = trendsLoading;
  const error = trendsError;
  const series = useMemo(() => trends?.series ?? [], [trends]);

  const totalCount = useMemo(() => series.reduce((s, p) => s + p.count, 0), [series]);
  const totalImporte = useMemo(() => series.reduce((s, p) => s + (p.importe ?? 0), 0), [series]);
  // La variación interanual la calcula el backend (365 días contra los 365
  // anteriores) y la deja en `null` cuando el año previo está incompleto. La
  // de aquí comparaba doce puntos contra una ventana más corta (ADR-014).
  // Sin las fuentes comparadas tampoco se enseña: una API anterior a ese campo
  // mezcla las que se añadieron por el camino, y la frase diría lo contrario.
  const fuentesComparadas = trends?.fuentes_comparadas ?? [];
  const hayComparacion = fuentesComparadas.length > 0;
  const yoyCount = hayComparacion ? (trends?.variacion_licitaciones ?? null) : null;
  const yoyImporte = hayComparacion ? (trends?.variacion_importe ?? null) : null;

  const cumulativeData = useMemo<CumulativePoint[]>(() => {
    const result: CumulativePoint[] = [];
    let acc = 0;
    for (const p of series) {
      acc += p.importe ?? 0;
      result.push({ period: p.period, importe_acumulado: acc });
    }
    return result;
  }, [series]);

  // Heatmap — cruce REAL (mes, estado) del backend, no un producto de marginales.
  const heatmapData = useMemo(() => heatmapFromCells(trends?.heatmap), [trends]);

  // Histogram: detect if log scale needed
  const histBins = trends?.histogram_bins ?? [];
  const histMax = Math.max(...histBins.map((b) => b.count), 1);
  const histMin = Math.min(...histBins.filter((b) => b.count > 0).map((b) => b.count), histMax);
  const useLogScale = histMax / histMin > 100;

  const forecastData = useMemo<ForecastRow[]>(
    () => splitForecastSeries(forecast?.series),
    [forecast],
  );

  return {
    series,
    mesPico: trends?.mes_pico ?? undefined,
    waterfall: trends?.waterfall ?? [],
    histBins,
    useLogScale,
    cumulativeData,
    heatmapData,
    totalCount,
    totalImporte,
    yoyCount,
    yoyImporte,
    fuentesComparadas,
    forecast,
    forecastData,
    forecastLoading,
    forecastMetric,
    setForecastMetric,
    isLoading,
    error,
    /** El «Reintentar» del error. */
    refetch: () => void refetchTrends(),
  };
}
