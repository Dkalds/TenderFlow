"use client";

import * as React from "react";
import { BarChart, Bar, CartesianGrid, XAxis, YAxis, Tooltip, ResponsiveContainer, Cell } from "recharts";
import { PanelEmpty } from "@/components/console/panel";
import { SERIE_PRINCIPAL, SERIE_RESTO } from "@/lib/chart-colors";
import { formatNumber, formatMonth } from "@/lib/utils";
import { CAJA_TOOLTIP } from "@/components/charts/chart-tooltip";

interface WaterfallPoint {
  period: string;
  delta: number;
  cumulative: number;
}

// Subida en el acento y bajada en gris; el signo va escrito en la cifra.
const colorDe = (sube: boolean) => (sube ? SERIE_PRINCIPAL : SERIE_RESTO);

export function WaterfallChart({
  data,
  "aria-label": ariaLabel,
}: {
  data: WaterfallPoint[];
  /** Qué mide el gráfico, para el lector de pantalla (no el tipo de gráfico). */
  "aria-label": string;
}) {
  const transformed = React.useMemo(
    () =>
      data.map((d) => ({
        ...d,
        base: Math.max(0, d.delta >= 0 ? d.cumulative - d.delta : d.cumulative),
        delta: Math.abs(d.delta),
        isPositive: d.delta >= 0,
      })),
    [data],
  );

  if (data.length === 0) {
    return <PanelEmpty size="sm" hint="No hay meses que comparar con el ámbito actual." />;
  }

  return (
    <div role="img" aria-label={ariaLabel} className="w-full">
      <ResponsiveContainer width="100%" height={260}>
        <BarChart accessibilityLayer data={transformed} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
          <CartesianGrid vertical={false} />
          <XAxis dataKey="period" tickFormatter={(m: string) => formatMonth(m, true)} minTickGap={16} />
          <YAxis width={48} tickFormatter={(v: number) => formatNumber(v)} />
          <Tooltip
            content={({ active, payload }) => {
              if (!active || !payload?.length) return null;
              const d = payload[0]?.payload as (typeof transformed)[number];
              const filas = [
                ["Cambio", `${d.isPositive ? "+" : "-"}${formatNumber(d.delta)}`, colorDe(d.isPositive)],
                ["Acumulado", formatNumber(d.cumulative), "hsl(var(--muted-foreground))"],
              ];
              return (
                <div role="tooltip" className={CAJA_TOOLTIP}>
                  <p className="text-foreground mb-1 font-semibold">{formatMonth(d.period, true)}</p>
                  <ul className="space-y-0.5">
                    {filas.map(([nombre, valor, color]) => (
                      <li key={nombre} className="flex items-center gap-2">
                        <span
                          aria-hidden
                          className="h-2 w-2 shrink-0 rounded-full"
                          style={{ backgroundColor: color }}
                        />
                        <span className="text-muted-foreground">{nombre}:</span>
                        <span className="text-foreground ml-auto font-medium">{valor}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              );
            }}
          />
          <Bar dataKey="base" stackId="waterfall" fill="transparent" />
          <Bar dataKey="delta" stackId="waterfall" maxBarSize={24} radius={2}>
            {transformed.map((entry, index) => (
              <Cell key={index} fill={colorDe(entry.isPositive)} />
            ))}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
