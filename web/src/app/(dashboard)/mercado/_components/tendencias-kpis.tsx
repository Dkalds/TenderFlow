"use client";

/**
 * La tira de Tendencias: totales de la serie, la variación interanual del
 * importe y el mes pico que publica el backend. La de licitaciones es el titular
 * de la vista y no se repite.
 */

import { StatCell, StatStrip } from "@/components/console/panel";
import { EMPTY, formatCurrency, formatMonth, formatNumber, formatPercent } from "@/lib/utils";

import type { MesPico } from "../_hooks/use-tendencias-view";

/** La variación va sin verde ni rojo: que se licite más no es bueno ni malo. */
export function TendenciasKpis({
  totalCount,
  totalImporte,
  yoyImporte,
  mesPico,
  isLoading,
}: {
  totalCount: number;
  totalImporte: number;
  /** `null` cuando no hay un año anterior comparable: lo decide la API. */
  yoyImporte: number | null;
  mesPico: MesPico | undefined;
  isLoading: boolean;
}) {
  return (
    <StatStrip columns={5}>
      <StatCell
        destacado
        className="col-span-2"
        label="Importe total"
        value={formatCurrency(totalImporte)}
        loading={isLoading}
      />
      <StatCell label="Licitaciones" value={formatNumber(totalCount)} loading={isLoading} />
      <StatCell
        label="Variación interanual del importe"
        value={yoyImporte != null ? `${yoyImporte >= 0 ? "+" : ""}${formatPercent(yoyImporte)}` : EMPTY}
        // Suma, no mediana: en 2026 veinte expedientes hacían un tercio del importe.
        // Mientras carga aún no se sabe si hay con qué comparar: no se da por perdido.
        hint={yoyImporte == null && !isLoading ? "Sin un año anterior comparable" : "Un solo contrato puede moverla"}
        loading={isLoading}
      />
      <StatCell
        className="max-lg:col-span-2"
        label="Mes con más importe"
        value={mesPico ? formatMonth(mesPico.mes, true) : EMPTY}
        hint={mesPico ? `${formatCurrency(mesPico.importe)} · ${formatNumber(mesPico.count)} licitaciones` : undefined}
        loading={isLoading}
      />
    </StatStrip>
  );
}
