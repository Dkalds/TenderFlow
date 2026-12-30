"use client";

import { Area, AreaChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { ChartErrorBoundary } from "@/components/charts/chart-error-boundary";
import { formatCompactCurrency, formatCurrency, formatMonth, formatNumber } from "@/lib/utils";
import { getSeriesColor, SERIE_RESTO } from "@/lib/chart-colors";

/** El grupo que la API forma con las tecnologías menos frecuentes. */
const OTRAS = "Otras";

export function TecnologiasEvolutionChart({
  data,
  techs,
  trendMetric,
}: {
  data: Record<string, number | string>[];
  /** De más a menos licitaciones: es el orden del apilado y el de la leyenda. */
  techs: string[];
  trendMetric: "count" | "importe";
}) {
  const enEuros = trendMetric === "importe";
  // «Otras» cierra la pila en gris, sin gastar un tono de la paleta.
  const series = [...techs.filter((t) => t !== OTRAS), ...techs.filter((t) => t === OTRAS)];
  const colorDe = (tech: string) => {
    if (tech === OTRAS) return SERIE_RESTO;
    const idx = series.indexOf(tech);
    return getSeriesColor(idx >= 7 ? idx + 1 : idx);
  };
  return (
    <ChartErrorBoundary>
      <ResponsiveContainer width="100%" height={340}>
        <AreaChart accessibilityLayer data={data} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
          <CartesianGrid vertical={false} />
          <XAxis dataKey="mes" tickFormatter={(m: string) => formatMonth(m, true)} minTickGap={16} />
          <YAxis
            width={enEuros ? 64 : 44}
            tickFormatter={(v: number) => (enEuros ? formatCompactCurrency(v) : formatNumber(v))}
          />
          <Tooltip formatter={(v) => (enEuros ? formatCurrency(Number(v)) : formatNumber(Number(v)))} />
          <Legend
            itemSorter={null}
            iconSize={0}
            // El icono de recharts toma el color del trazo, que aquí es el del papel: no se vería.
            formatter={(nombre: string) => (
              <span className="text-foreground text-tf-meta inline-flex items-center gap-1.5">
                <svg viewBox="0 0 8 8" className="size-2 flex-none" aria-hidden="true">
                  <circle cx="4" cy="4" r="4" fill={colorDe(nombre)} />
                </svg>
                {nombre}
              </span>
            )}
          />
          {series.map((tech) => (
            <Area
              key={tech}
              type="linear"
              dataKey={tech}
              name={tech}
              stackId="1"
              stroke="hsl(var(--card))"
              strokeWidth={1}
              fill={colorDe(tech)}
              fillOpacity={0.85}
            />
          ))}
        </AreaChart>
      </ResponsiveContainer>
    </ChartErrorBoundary>
  );
}
