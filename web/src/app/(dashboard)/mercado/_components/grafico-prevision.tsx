"use client";

import { Area, AreaChart, CartesianGrid, Line, Tooltip, XAxis, YAxis } from "recharts";

import { LienzoGrafico } from "@/components/charts/lienzo-grafico";
import { SERIE_PRINCIPAL } from "@/lib/chart-colors";
import { formatMonth } from "@/lib/utils";

import type { ForecastRow } from "../_hooks/forecast-series";

/** Histórico y previsión con su banda; lo comparten Tendencias y Tendencias CPV. */
export function GraficoPrevision({
  data,
  alto,
  formato,
}: {
  data: ForecastRow[];
  alto: number;
  formato?: (valor: number) => string;
}) {
  const linea = { type: "monotone", stroke: SERIE_PRINCIPAL, strokeWidth: 2, dot: { r: 2 } } as const;
  return (
    <LienzoGrafico alto={alto}>
      <AreaChart accessibilityLayer data={data}>
        <CartesianGrid />
        <XAxis dataKey="mes" tickFormatter={(m: string) => formatMonth(m, true)} minTickGap={16} />
        <YAxis tick={{ fontSize: 12 }} tickFormatter={formato && ((v: number) => formato(v))} />
        <Tooltip formatter={formato && ((value) => [formato(value as number), ""])} />
        {/* Banda aproximada */}
        <Area
          type="monotone"
          dataKey="upper"
          stroke="none"
          fill={SERIE_PRINCIPAL}
          fillOpacity={0.1}
          name="Banda (máximo)"
        />
        {/* "Goma" de la banda: el token de fondo de la card (no blanco) para que sea theme-safe en dark mode. */}
        <Area
          type="monotone"
          dataKey="lower"
          stroke="none"
          fill="hsl(var(--card))"
          fillOpacity={1}
          name="Banda (mínimo)"
        />
        <Line {...linea} dataKey="historico" name="Histórico" />
        <Line {...linea} dataKey="forecast_val" strokeDasharray="6 3" name="Previsión" />
      </AreaChart>
    </LienzoGrafico>
  );
}
