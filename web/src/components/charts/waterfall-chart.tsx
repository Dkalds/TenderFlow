"use client";

import * as React from "react";
import { BarChart, Bar, CartesianGrid, XAxis, YAxis, Tooltip, ResponsiveContainer, Cell } from "recharts";
import { PanelEmpty } from "@/components/console/panel";
import { SERIE_PRINCIPAL, SERIE_RESTO } from "@/lib/chart-colors";
import { cn, formatNumber, formatMonth } from "@/lib/utils";
import { ChartTooltip } from "@/components/charts/chart-tooltip";

interface WaterfallPoint {
  period: string;
  delta: number;
  cumulative: number;
}

interface WaterfallChartProps {
  data: WaterfallPoint[];
  height?: number;
  className?: string;
  /** Qué mide el gráfico, para el lector de pantalla (no el tipo de gráfico). */
  "aria-label"?: string;
}

interface TransformedPoint {
  period: string;
  base: number;
  delta: number;
  cumulative: number;
  isPositive: boolean;
}

export function WaterfallChart({
  data,
  height = 300,
  className,
  "aria-label": ariaLabel = "Gráfico de cascada",
}: WaterfallChartProps) {
  const transformed = React.useMemo<TransformedPoint[]>(() => {
    if (!data || data.length === 0) return [];
    return data.map((d) => {
      const base = d.delta >= 0 ? d.cumulative - d.delta : d.cumulative;
      return {
        period: d.period,
        base: Math.max(0, base),
        delta: Math.abs(d.delta),
        cumulative: d.cumulative,
        isPositive: d.delta >= 0,
      };
    });
  }, [data]);

  if (!data || data.length === 0) {
    return <PanelEmpty size="sm" hint="No hay meses que comparar con el ámbito actual." />;
  }

  return (
    <div role="img" aria-label={ariaLabel} className={cn("w-full", className)}>
      <ResponsiveContainer width="100%" height={height}>
        <BarChart accessibilityLayer data={transformed} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
          <CartesianGrid vertical={false} />
          <XAxis dataKey="period" tickFormatter={(m: string) => formatMonth(m, true)} minTickGap={16} />
          <YAxis width={48} tickFormatter={(v: number) => formatNumber(v)} />
          <Tooltip
            content={({ active, payload }) => {
              if (!active || !payload?.length) return null;
              const d = payload[0]?.payload as TransformedPoint;
              // Subida en el acento y bajada en gris, como las barras; el signo
              // va escrito en la cifra.
              const deltaColor = d.isPositive ? SERIE_PRINCIPAL : SERIE_RESTO;
              return (
                <ChartTooltip
                  active
                  label={formatMonth(d.period)}
                  payload={[
                    {
                      name: "Cambio",
                      value: `${d.isPositive ? "+" : "-"}${formatNumber(d.delta)}`,
                      color: deltaColor,
                    },
                    {
                      name: "Acumulado",
                      value: formatNumber(d.cumulative),
                      color: "hsl(var(--muted-foreground))",
                    },
                  ]}
                />
              );
            }}
          />
          <Bar dataKey="base" stackId="waterfall" fill="transparent" />
          <Bar dataKey="delta" stackId="waterfall" maxBarSize={24} radius={2}>
            {transformed.map((entry, index) => (
              <Cell key={index} fill={entry.isPositive ? SERIE_PRINCIPAL : SERIE_RESTO} />
            ))}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
