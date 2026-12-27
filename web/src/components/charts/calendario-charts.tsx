"use client";

import { BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, Legend } from "recharts";
import { ChartErrorBoundary } from "@/components/charts/chart-error-boundary";
import { SERIE_PRINCIPAL, SERIES_SOBRIAS } from "@/lib/chart-colors";
import { formatCurrency, formatNumber, formatCompactCurrency, formatMonth } from "@/lib/utils";

/* ── Types ─────────────────────────────────────────────────────── */

interface MonthlyEntry {
  mes: string;
  /** Publicaciones o cierres del mes, según la vista; lo nombra `etiqueta`. */
  count: number;
  importe: number;
}

interface DowEntry {
  dia: string;
  promedio: number;
}

/* ── Exported chart components ─────────────────────────────────── */

export function CalendarioMonthlyChart({
  data,
  etiqueta = "Publicaciones",
}: {
  data: MonthlyEntry[];
  etiqueta?: string;
}) {
  return (
    <ChartErrorBoundary>
      <ResponsiveContainer width="100%" height={300}>
        <BarChart accessibilityLayer data={data}>
          <CartesianGrid />
          <XAxis dataKey="mes" tickFormatter={(m: string) => formatMonth(m, true)} minTickGap={16} />
          <YAxis yAxisId="left" tick={{ fontSize: 12 }} />
          <YAxis
            yAxisId="right"
            orientation="right"
            tick={{ fontSize: 12 }}
            tickFormatter={(v: number) => formatCompactCurrency(v)}
          />
          <Tooltip
            formatter={(value, name) =>
              name === "Importe" ? formatCurrency(Number(value ?? 0)) : formatNumber(Number(value ?? 0))
            }
          />
          <Legend />
          <Bar
            yAxisId="left"
            dataKey="count"
            fill={SERIE_PRINCIPAL}
            maxBarSize={28}
            radius={[4, 4, 0, 0]}
            name={etiqueta}
          />
          <Bar
            yAxisId="right"
            dataKey="importe"
            fill={SERIES_SOBRIAS[2]}
            maxBarSize={28}
            radius={[4, 4, 0, 0]}
            name="Importe"
          />
        </BarChart>
      </ResponsiveContainer>
    </ChartErrorBoundary>
  );
}

export function CalendarioDowChart({ data }: { data: DowEntry[] }) {
  return (
    <ChartErrorBoundary>
      <ResponsiveContainer width="100%" height={200}>
        <BarChart accessibilityLayer data={data}>
          <CartesianGrid />
          <XAxis dataKey="dia" tick={{ fontSize: 12 }} />
          <YAxis tick={{ fontSize: 12 }} />
          <Tooltip />
          <Bar dataKey="promedio" fill={SERIE_PRINCIPAL} maxBarSize={28} radius={[4, 4, 0, 0]} name="Promedio diario" />
        </BarChart>
      </ResponsiveContainer>
    </ChartErrorBoundary>
  );
}
