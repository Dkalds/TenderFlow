"use client";

/**
 * Datos y series de la vista Tecnologías.
 *
 * Las tres peticiones (agregado, detalle de la tecnología elegida y top por
 * score) y todas las transformaciones de presentación viven aquí. Ninguna
 * inventa analítica: pivotan, ordenan y recortan lo que el backend ya calculó
 * sobre el dataset completo (ADR-014). Los cruces por mes, comunidad y órgano
 * llegan ya desglosados y aquí sólo se giran de filas a columnas.
 */

import { useMemo, useState } from "react";

import { useFilteredQuery } from "@/hooks/use-filtered-query";
import { organizacionResuelta, useActiveOrganizationId } from "@/hooks/use-organization";
import type { Schemas } from "@/lib/api-types";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";

// Las formas salen del esquema generado (`useFilteredQuery` las deriva de la ruta).
export type TecnologiaItem = Schemas["TecnologiaEntry"];
export type TecnologiasResponse = Schemas["TecnologiasResult"];
export type DetalleResponse = Schemas["TecnologiaDetalleResult"];

/** Oportunidad puntuada tal como la da `/analytics/scoring`: el id es `id_externo`. */
export type ScoredItem = Schemas["ScoredOpportunity"];

/** Matriz de tecnología contra otra dimensión (órgano o comunidad), ordenada por totales. */
export interface HeatmapMatrix {
  techs: string[];
  columnas: string[];
  /** Licitaciones por `tecnología||columna`. */
  cell: Map<string, number>;
  maxVal: number;
}

export type TrendMetric = "count" | "importe";

/** Tecnologías que caben en cada gráfico de barras; el resto está en la tabla. */
const MAX_BARRAS = 15;

/** Gira las filas de un cruce a matriz. Sin filas no hay matriz: no se fabrica una vacía. */
function cruzar<T extends { tecnologia: string; count: number }>(
  filas: T[],
  columnaDe: (fila: T) => string,
): HeatmapMatrix | null {
  if (filas.length === 0) return null;
  const porTecnologia = new Map<string, number>();
  const porColumna = new Map<string, number>();
  const cell = new Map<string, number>();
  for (const fila of filas) {
    const columna = columnaDe(fila);
    porTecnologia.set(fila.tecnologia, (porTecnologia.get(fila.tecnologia) ?? 0) + fila.count);
    porColumna.set(columna, (porColumna.get(columna) ?? 0) + fila.count);
    cell.set(`${fila.tecnologia}||${columna}`, fila.count);
  }
  const deMasAMenos = (totales: Map<string, number>) =>
    [...totales.entries()].sort((a, b) => b[1] - a[1]).map(([nombre]) => nombre);
  return {
    techs: deMasAMenos(porTecnologia),
    columnas: deMasAMenos(porColumna),
    cell,
    maxVal: Math.max(...cell.values()),
  };
}

export function useTecnologiasView() {
  const [filter, setFilter] = useState("");
  const [selectedTech, setSelectedTech] = useState<string>("");
  const [trendMetric, setTrendMetric] = useState<TrendMetric>("count");

  const { data, isLoading, error, refetch } = useFilteredQuery(
    ["analytics", "tecnologias"],
    "/api/v1/analytics/tecnologias",
    // El error lo pinta la vista en línea (PanelError): sin toast además.
    { staleTime: 5 * 60 * 1000, meta: META_ERROR_EN_LINEA },
  );

  // Detalle de la tecnología elegida en la vista (sólo si hay una elegida).
  //
  // Si la URL ya filtra por tecnología (`?tecnologia=SAP`) y en la vista se
  // elige otra, el detalle es el de la **elegida**: el endpoint admite una sola
  // tecnología y no puede cruzar las dos, y el panel se titula con la elegida,
  // así que pedir la de la URL enseñaba el detalle de SAP bajo «Oracle». Por eso
  // va como `overrideParams` (gana al ámbito) y no como `extraParams` (pierde).
  // El resto del ámbito (CCAA, fechas…) sí se aplica, y el agregado de arriba
  // sigue acotado por la tecnología de la URL.
  const {
    data: detalle,
    isLoading: detalleLoading,
    error: detalleError,
    refetch: refetchDetalle,
  } = useFilteredQuery(
    ["analytics", "tecnologias", "detail", selectedTech],
    "/api/v1/analytics/tecnologias/detail",
    { enabled: !!selectedTech, staleTime: 5 * 60 * 1000, meta: META_ERROR_EN_LINEA },
    undefined,
    undefined,
    selectedTech ? { tecnologia: selectedTech } : undefined,
  );

  // Top scored opportunities
  // Con la organización activa: el score sale de su perfil, y en la clave
  // (los params van en ella) para no servir el de otra al cambiar.
  const organizationId = useActiveOrganizationId();
  const { data: scoringData, isLoading: scoredLoading } = useFilteredQuery(
    ["analytics", "scoring", "top20"],
    "/api/v1/analytics/scoring",
    { staleTime: 5 * 60 * 1000, enabled: organizacionResuelta(organizationId) },
    organizationId != null ? { limit: "20", organization_id: String(organizationId) } : { limit: "20" },
  );

  const items = useMemo(() => data?.tecnologias ?? [], [data]);

  const volumeBar = useMemo(() => [...items].sort((a, b) => b.count - a.count).slice(0, MAX_BARRAS), [items]);
  const importeBar = useMemo(
    () =>
      items
        .filter((i) => i.importe > 0)
        .sort((a, b) => b.importe - a.importe)
        .slice(0, MAX_BARRAS),
    [items],
  );

  const filteredItems = useMemo(() => {
    if (!filter) return items;
    const q = filter.toLowerCase();
    return items.filter((i) => i.tecnologia.toLowerCase().includes(q));
  }, [items, filter]);

  // Monthly evolution split by technology (stacked area)
  const evol = useMemo(() => data?.evolucion_mensual ?? [], [data]);
  const evolTechs = useMemo(() => {
    const totals = new Map<string, number>();
    for (const e of evol) totals.set(e.tecnologia, (totals.get(e.tecnologia) ?? 0) + e.count);
    return [...totals.entries()].sort((a, b) => b[1] - a[1]).map(([t]) => t);
  }, [evol]);
  const evolData = useMemo(() => {
    const byMes = new Map<string, Record<string, number | string>>();
    for (const e of evol) {
      // El cruce viene de un `GROUP BY mes, tecnología`: el par que no viene es un
      // cero de verdad, y sin él el área apilada se corta.
      if (!byMes.has(e.mes)) byMes.set(e.mes, { mes: e.mes, ...Object.fromEntries(evolTechs.map((t) => [t, 0])) });
      const row = byMes.get(e.mes)!;
      const prev = (row[e.tecnologia] as number) ?? 0;
      row[e.tecnologia] = prev + (trendMetric === "importe" ? e.importe : e.count);
    }
    return [...byMes.values()].sort((a, b) => String(a.mes).localeCompare(String(b.mes)));
  }, [evol, evolTechs, trendMetric]);

  const heatmapOrganos = useMemo(() => cruzar(data?.cross_organo ?? [], (c) => c.organo), [data]);
  const heatmapCcaa = useMemo(() => cruzar(data?.cross_geo ?? [], (c) => c.ccaa), [data]);

  return {
    data,
    items,
    filteredItems,
    volumeBar,
    importeBar,
    evolData,
    evolTechs,
    heatmapOrganos,
    heatmapCcaa,
    detalle,
    detalleLoading,
    /** El fallo del detalle: se dice en su panel, no como una tabla vacía. */
    detalleError,
    refetchDetalle: () => void refetchDetalle(),
    scoredItems: scoringData?.opportunities ?? [],
    scoredLoading,
    filter,
    setFilter,
    selectedTech,
    setSelectedTech,
    trendMetric,
    setTrendMetric,
    isLoading,
    error,
    /** El «Reintentar» del error. */
    refetch: () => void refetch(),
  };
}
