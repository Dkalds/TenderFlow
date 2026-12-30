"use client";

/** El gráfico de previsión de Tiempo y de CPV: histórico en continua, estimación en discontinua y su banda. */

import { Area, AreaChart, CartesianGrid, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { ChartErrorBoundary } from "@/components/charts/chart-error-boundary";
import { SERIE_PRINCIPAL } from "@/lib/chart-colors";
import { formatCompactCurrency, formatCurrency, formatMonth, formatNumber } from "@/lib/utils";

import type { ForecastRow } from "../_hooks/forecast-series";

/** Un área entre los dos bordes, y no dos áreas con la de abajo tapada: así la rejilla se ve entera. */
const banda = (fila: ForecastRow) => (fila.lower != null && fila.upper != null ? [fila.lower, fila.upper] : undefined);

export function GraficoPrevision({ data, enEuros = false }: { data: ForecastRow[]; enEuros?: boolean }) {
  const formato = enEuros ? formatCurrency : formatNumber;
  return (
    <ChartErrorBoundary>
      <ResponsiveContainer width="100%" height={300}>
        <AreaChart accessibilityLayer data={data} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
          <CartesianGrid vertical={false} />
          <XAxis dataKey="mes" tickFormatter={(m: string) => formatMonth(m, true)} minTickGap={16} />
          <YAxis
            width={enEuros ? 80 : 44}
            tickFormatter={(v: number) => (enEuros ? formatCompactCurrency(v) : formatNumber(v))}
          />
          <Tooltip
            formatter={(value) =>
              Array.isArray(value) ? value.map((v) => formato(Number(v))).join(" a ") : formato(Number(value))
            }
          />
          <Area
            type="monotone"
            dataKey={banda}
            stroke="none"
            fill={SERIE_PRINCIPAL}
            fillOpacity={0.12}
            activeDot={false}
            name="Banda"
          />
          <Line
            type="monotone"
            dataKey="historico"
            stroke={SERIE_PRINCIPAL}
            strokeWidth={2}
            dot={{ r: 2 }}
            name="Histórico"
          />
          <Line
            type="monotone"
            dataKey="forecast_val"
            stroke={SERIE_PRINCIPAL}
            strokeWidth={2}
            strokeDasharray="6 3"
            dot={{ r: 2, strokeDasharray: "none" }}
            name="Previsión"
          />
        </AreaChart>
      </ResponsiveContainer>
    </ChartErrorBoundary>
  );
}
