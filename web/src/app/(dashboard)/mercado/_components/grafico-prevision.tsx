"use client";

/** El gráfico de previsión de Tiempo y de CPV: histórico en continua, estimación en discontinua y su banda. */

import { Area, AreaChart, CartesianGrid, Line, Tooltip, XAxis, YAxis } from "recharts";

import { LienzoGrafico } from "@/components/charts/lienzo-grafico";
import { SERIE_PRINCIPAL } from "@/lib/chart-colors";
import { formatCompactCurrency, formatCurrency, formatMonth, formatNumber } from "@/lib/utils";

import type { ForecastRow } from "../_hooks/forecast-series";

/** Un área entre los dos bordes, y no dos áreas con la de abajo tapada: así la rejilla se ve entera. */
const banda = (fila: ForecastRow) => (fila.lower != null && fila.upper != null ? [fila.lower, fila.upper] : undefined);

const LINEA = { type: "monotone", stroke: SERIE_PRINCIPAL, strokeWidth: 2 } as const;

export function GraficoPrevision({ data, enEuros = false }: { data: ForecastRow[]; enEuros?: boolean }) {
  const formato = enEuros ? formatCurrency : formatNumber;
  return (
    <LienzoGrafico alto={300}>
      <AreaChart accessibilityLayer data={data} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
        <CartesianGrid vertical={false} />
        <XAxis dataKey="mes" tickFormatter={(m: string) => formatMonth(m, true)} minTickGap={16} />
        <YAxis
          width={enEuros ? 80 : 44}
          tickFormatter={(v: number) => (enEuros ? formatCompactCurrency(v) : formatNumber(v))}
        />
        <Tooltip
          labelFormatter={(m) => formatMonth(String(m), true)}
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
        <Line {...LINEA} dataKey="historico" dot={{ r: 2 }} name="Histórico" />
        <Line
          {...LINEA}
          dataKey="forecast_val"
          strokeDasharray="6 3"
          dot={{ r: 2, strokeDasharray: "none" }}
          name="Previsión"
        />
      </AreaChart>
    </LienzoGrafico>
  );
}
