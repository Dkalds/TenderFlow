"use client";

/**
 * La tira de cinco KPIs de Tendencias: totales de la serie, las dos variaciones
 * interanuales y el mes pico que publica el backend.
 */

import { StatCell, StatStrip } from "@/components/console/panel";
import { EMPTY, formatCurrency, formatMonth, formatNumber, formatPercent } from "@/lib/utils";

import type { MesPico } from "../_hooks/use-tendencias-view";

/** Las variaciones van sin verde ni rojo: que se licite más no es bueno ni malo. */
export function TendenciasKpis({
  totalCount,
  totalImporte,
  yoyCount,
  yoyImporte,
  mesPico,
  isLoading,
}: {
  totalCount: number;
  totalImporte: number;
  /** `null` cuando la serie no cubre dos años completos: el YoY no es calculable. */
  yoyCount: number | null;
  yoyImporte: number | null;
  mesPico: MesPico | undefined;
  isLoading: boolean;
}) {
  return (
    <StatStrip columns={5}>
      <StatCell label="Licitaciones" value={formatNumber(totalCount)} loading={isLoading} />
      <StatCell label="Importe total" value={formatCurrency(totalImporte)} loading={isLoading} />
      <StatCell
        label="Variación interanual (licitaciones)"
        value={yoyCount != null ? `${yoyCount >= 0 ? "+" : ""}${formatPercent(yoyCount)}` : EMPTY}
        hint={yoyCount == null ? "Hace falta el año anterior completo" : "Las mismas fuentes los dos años"}
        loading={isLoading}
      />
      <StatCell
        label="Variación interanual (importe)"
        value={yoyImporte != null ? `${yoyImporte >= 0 ? "+" : ""}${formatPercent(yoyImporte)}` : EMPTY}
        // Suma, no mediana: en 2026 veinte expedientes hacían un tercio del importe.
        hint={yoyImporte == null ? "Hace falta el año anterior completo" : "Un contrato muy grande la mueve"}
        loading={isLoading}
      />
      <StatCell
        label="Mes con más importe"
        value={mesPico ? formatMonth(mesPico.mes, true) : EMPTY}
        hint={
          mesPico
            ? `${formatCurrency(mesPico.importe)} · ${formatNumber(mesPico.count)} licitaciones`
            : undefined
        }
        loading={isLoading}
      />
    </StatStrip>
  );
}
