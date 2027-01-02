"use client";

import { BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, Cell, Legend, Line, LineChart } from "recharts";
import { LienzoGrafico } from "@/components/charts/lienzo-grafico";
import type { Schemas } from "@/lib/api-types";
import { CHART_SERIES, URGENCY_COLORS } from "@/lib/chart-colors";
import { formatPercent, formatMonth } from "@/lib/utils";

function barColor(pct: number): string {
  if (pct >= 90) return URGENCY_COLORS.low;
  if (pct >= 70) return URGENCY_COLORS.medium;
  return URGENCY_COLORS.critical;
}

/* ── Exported chart components ─────────────────────────────────── */

export function CalidadCompletenessChart({ data }: { data: Schemas["ColumnCompleteness"][] }) {
  return (
    <LienzoGrafico alto={Math.max(data.length * 40, 200)}>
      <BarChart accessibilityLayer data={data} layout="vertical" margin={{ top: 5, right: 30, left: 80, bottom: 5 }}>
        <CartesianGrid horizontal={false} />
        <XAxis type="number" domain={[0, 100]} unit="%" />
        <YAxis type="category" dataKey="columna" width={75} tick={{ fontSize: 12 }} />
        <Tooltip formatter={(value) => [formatPercent(Number(value)), "Completitud"]} />
        <Bar dataKey="pct" isAnimationActive={false} radius={[0, 4, 4, 0]} barSize={20}>
          {data.map((entry, idx) => (
            <Cell key={idx} fill={barColor(entry.pct)} />
          ))}
        </Bar>
      </BarChart>
    </LienzoGrafico>
  );
}

/* ── Tendencia de completitud (RFC calidad #3) ─────────────────── */

type CompletitudMesEntry = Omit<Schemas["CompletitudMes"], "total">;

const TENDENCIA_SERIES: { key: keyof Omit<CompletitudMesEntry, "mes">; name: string }[] = [
  { key: "pct_cpv", name: "CPV" },
  { key: "pct_importe", name: "Importe" },
  { key: "pct_organo", name: "Órgano" },
  { key: "pct_fecha_limite", name: "Fecha límite" },
];

export function CalidadTendenciaChart({ data }: { data: CompletitudMesEntry[] }) {
  return (
    <LienzoGrafico alto={260}>
      <LineChart accessibilityLayer data={data} margin={{ top: 5, right: 20, left: 0, bottom: 5 }}>
        <CartesianGrid />
        <XAxis dataKey="mes" tickFormatter={(m: string) => formatMonth(m, true)} minTickGap={16} />
        <YAxis domain={[0, 100]} unit="%" tick={{ fontSize: 12 }} />
        <Tooltip
          labelFormatter={(m) => formatMonth(String(m), true)}
          formatter={(value, name) => [formatPercent(Number(value)), name]}
        />
        <Legend />
        {TENDENCIA_SERIES.map((s, i) => (
          <Line
            key={s.key}
            type="monotone"
            dataKey={s.key}
            name={s.name}
            stroke={CHART_SERIES[i % CHART_SERIES.length]}
            strokeWidth={2}
            dot={{ r: 2 }}
            isAnimationActive={false}
          />
        ))}
      </LineChart>
    </LienzoGrafico>
  );
}
