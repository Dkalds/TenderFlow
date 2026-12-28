"use client";

import { BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip } from "recharts";
import { LienzoGrafico } from "@/components/charts/lienzo-grafico";
import { Tarta } from "@/components/charts/tarta";
import { formatCurrency, formatNumber } from "@/lib/utils";
import { CHART_SERIES } from "@/lib/chart-colors";
import { chartClickField } from "@/lib/chart-interaction";

interface GeoBarEntry {
  ccaa: string;
  count: number;
  importe: number;
  pct: number;
}

interface GeoPieEntry {
  ccaa: string;
  importe: number;
}

export function GeografiaBarChart({ data, onSelect }: { data: GeoBarEntry[]; onSelect?: (ccaa: string) => void }) {
  return (
    <LienzoGrafico alto={Math.max(300, data.length * 30)}>
      <BarChart
        accessibilityLayer
        data={data}
        layout="vertical"
        margin={{ left: 120 }}
        className={onSelect ? "cursor-pointer" : undefined}
      >
        <CartesianGrid strokeDasharray="3 3" className="stroke-border" />
        <XAxis type="number" tick={{ fontSize: 12 }} />
        <YAxis dataKey="ccaa" type="category" width={120} tick={{ fontSize: 12 }} />
        <Tooltip formatter={(value) => [formatNumber(value as number), "Licitaciones"]} />
        <Bar
          dataKey="count"
          fill={CHART_SERIES[0]}
          radius={[0, 4, 4, 0]}
          onClick={(entry) => {
            const ccaa = chartClickField(entry, "ccaa");
            if (ccaa) onSelect?.(ccaa);
          }}
        />
      </BarChart>
    </LienzoGrafico>
  );
}

export function GeografiaPieChart({ data, onSelect }: { data: GeoPieEntry[]; onSelect?: (ccaa: string) => void }) {
  return <Tarta data={data} medida="importe" nombre="ccaa" formato={formatCurrency} onSelect={onSelect} />;
}
