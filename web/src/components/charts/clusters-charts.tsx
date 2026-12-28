"use client";

import { BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, Cell } from "recharts";
import { CAJA_TOOLTIP } from "@/components/charts/chart-tooltip";
import { LienzoGrafico } from "@/components/charts/lienzo-grafico";
import { formatCurrency, formatNumber, formatCompactCurrency } from "@/lib/utils";
import { getSeriesColor } from "@/lib/chart-colors";

interface ClusterBarEntry {
  label: string;
  n: number;
  cluster_id: number;
}

export interface BoxDatum {
  label: string;
  _pad: number;
  _low: number;
  _boxLow: number;
  _boxHigh: number;
  _high: number;
  min: number;
  q1: number;
  median: number;
  q3: number;
  max: number;
  color: string;
}

const MEDIDAS_CAJA = [
  ["Máximo", "max"],
  ["Q3", "q3"],
  ["Mediana", "median"],
  ["Q1", "q1"],
  ["Mínimo", "min"],
] as const;

function BoxTooltip({ active, payload }: { active?: boolean; payload?: { payload: BoxDatum }[] }) {
  if (!active || !payload || payload.length === 0) return null;
  const d = payload[0].payload;
  return (
    <div className={CAJA_TOOLTIP}>
      <p className="text-foreground mb-1 font-semibold">{d.label}</p>
      <dl className="space-y-0.5">
        {MEDIDAS_CAJA.map(([rotulo, medida]) => (
          <div key={medida} className="flex items-center justify-between gap-3">
            <dt className="text-muted-foreground">{rotulo}</dt>
            <dd className={medida === "median" ? "text-primary font-semibold" : "font-medium"}>
              {formatCurrency(d[medida])}
            </dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

export function ClustersBarChart({ data }: { data: ClusterBarEntry[] }) {
  return (
    <LienzoGrafico alto={Math.max(320, data.length * 32)}>
      <BarChart accessibilityLayer data={data} layout="vertical" margin={{ left: 150 }}>
        <CartesianGrid />
        <XAxis type="number" tick={{ fontSize: 11 }} />
        <YAxis dataKey="label" type="category" width={150} tick={{ fontSize: 10 }} />
        <Tooltip formatter={(v) => [formatNumber(v as number), "Licitaciones"]} />
        <Bar dataKey="n" radius={[0, 4, 4, 0]}>
          {data.map((_, i) => (
            <Cell key={i} fill={getSeriesColor(i)} />
          ))}
        </Bar>
      </BarChart>
    </LienzoGrafico>
  );
}

export function ClustersBoxChart({ data }: { data: BoxDatum[] }) {
  return (
    <LienzoGrafico alto={Math.max(320, data.length * 32)}>
      <BarChart accessibilityLayer data={data} layout="vertical" margin={{ left: 130 }}>
        <CartesianGrid />
        <XAxis type="number" tick={{ fontSize: 10 }} tickFormatter={(v: number) => formatCompactCurrency(v)} />
        <YAxis dataKey="label" type="category" width={120} tick={{ fontSize: 10 }} />
        <Tooltip content={<BoxTooltip />} />
        <Bar dataKey="_pad" stackId="b" fill="transparent" />
        <Bar dataKey="_low" stackId="b" fill="hsl(var(--muted-foreground))" fillOpacity={0.2} />
        <Bar dataKey="_boxLow" stackId="b">
          {data.map((b, i) => (
            <Cell key={i} fill={b.color} fillOpacity={0.95} />
          ))}
        </Bar>
        <Bar dataKey="_boxHigh" stackId="b">
          {data.map((b, i) => (
            <Cell key={i} fill={b.color} fillOpacity={0.55} />
          ))}
        </Bar>
        <Bar dataKey="_high" stackId="b" fill="hsl(var(--muted-foreground))" fillOpacity={0.2} />
      </BarChart>
    </LienzoGrafico>
  );
}
