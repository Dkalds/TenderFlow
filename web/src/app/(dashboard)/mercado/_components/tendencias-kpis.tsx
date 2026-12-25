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
  /** `null` cuando no hay un año anterior comparable: lo decide la API. */
  yoyCount: number | null;
  yoyImporte: number | null;
  mesPico: MesPico | undefined;
  isLoading: boolean;
}) {
  // Mientras carga aún no se sabe si hay con qué comparar: no se da por perdido.
  const sinComparar = (variacion: number | null) => variacion == null && !isLoading;
  return (
    <StatStrip columns={5}>
      <StatCell label="Licitaciones" value={formatNumber(totalCount)} loading={isLoading} />
      <StatCell label="Importe total" value={formatCurrency(totalImporte)} loading={isLoading} />
      <StatCell
        label="Variación interanual (licitaciones)"
        value={yoyCount != null ? `${yoyCount >= 0 ? "+" : ""}${formatPercent(yoyCount)}` : EMPTY}
        hint={sinComparar(yoyCount) ?"Sin un año anterior comparable" : "Las mismas fuentes los dos años"}
        loading={isLoading}
      />
      <StatCell
        label="Variación interanual (importe)"
        value={yoyImporte != null ? `${yoyImporte >= 0 ? "+" : ""}${formatPercent(yoyImporte)}` : EMPTY}
        // Suma, no mediana: en 2026 veinte expedientes hacían un tercio del importe.
        hint={sinComparar(yoyImporte) ?"Sin un año anterior comparable" : "Un solo contrato puede moverla"}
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
