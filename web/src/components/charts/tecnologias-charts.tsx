"use client";

import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  PieChart,
  Pie,
  Cell,
  Legend,
  AreaChart,
  Area,
} from "recharts";
import { LienzoGrafico } from "@/components/charts/lienzo-grafico";
import { formatCurrency, formatNumber, formatPercent, formatCompactCurrency, formatMonth } from "@/lib/utils";
import { getSeriesColor } from "@/lib/chart-colors";

interface TecnologiaVolumen {
  tecnologia: string;
  count: number;
  importe: number;
}

export function TecnologiasEvolutionChart({
  data,
  techs,
  trendMetric,
}: {
  data: Record<string, number | string>[];
  techs: string[];
  trendMetric: "count" | "importe";
}) {
  const formato = trendMetric === "importe" ? formatCurrency : formatNumber;
  return (
    <LienzoGrafico alto={340}>
      <AreaChart accessibilityLayer data={data}>
        <CartesianGrid />
        <XAxis dataKey="mes" tickFormatter={(m: string) => formatMonth(m, true)} minTickGap={16} />
        <YAxis tick={{ fontSize: 11 }} tickFormatter={(v: number) => formato(v)} />
        <Tooltip formatter={(v, name) => [formato(v as number), name as string]} />
        <Legend />
        {techs.map((tech, idx) => (
          <Area
            key={tech}
            type="monotone"
            dataKey={tech}
            name={tech}
            stackId="1"
            stroke={getSeriesColor(idx)}
            fill={getSeriesColor(idx)}
            fillOpacity={0.5}
          />
        ))}
      </AreaChart>
    </LienzoGrafico>
  );
}

/** Barras por tecnología: su número de licitaciones o su importe, con la otra medida en el tooltip. */
export function TecnologiasBarChart({
  data,
  metrica,
}: {
  data: (TecnologiaVolumen & { _color: string })[];
  metrica: "count" | "importe";
}) {
  const porImporte = metrica === "importe";
  return (
    <LienzoGrafico alto={Math.max(300, data.length * 28)}>
      <BarChart accessibilityLayer data={data} layout="vertical" margin={{ left: 110 }}>
        <CartesianGrid />
        <XAxis
          type="number"
          tick={{ fontSize: 11 }}
          tickFormatter={porImporte ? (v: number) => formatCompactCurrency(v) : undefined}
        />
        <YAxis dataKey="tecnologia" type="category" width={100} tick={{ fontSize: 11 }} />
        <Tooltip
          formatter={(_v, _n, p) => {
            const { count = 0, importe = 0 } = (p?.payload ?? {}) as Partial<TecnologiaVolumen>;
            const partes = [`${formatNumber(count)} lic`, formatCurrency(importe)];
            return [(porImporte ? partes.reverse() : partes).join(" · "), porImporte ? "Importe" : "Volumen"];
          }}
        />
        <Bar dataKey={metrica} radius={[0, 4, 4, 0]}>
          {data.map((entry, idx) => (
            <Cell key={idx} fill={entry._color} />
          ))}
        </Bar>
      </BarChart>
    </LienzoGrafico>
  );
}

export function TecnologiasDonutChart({ data }: { data: TecnologiaVolumen[] }) {
  return (
    <LienzoGrafico alto={400}>
      <PieChart>
        <Pie
          data={data}
          dataKey="count"
          nameKey="tecnologia"
          cx="50%"
          cy="50%"
          innerRadius={70}
          outerRadius={140}
          label={({ name, percent }: { name?: string; percent?: number }) =>
            `${name ?? ""} (${formatPercent((percent ?? 0) * 100)})`
          }
          labelLine={{ strokeWidth: 1 }}
        >
          {data.map((_, idx) => (
            <Cell key={idx} fill={getSeriesColor(idx)} />
          ))}
        </Pie>
        <Tooltip formatter={(value) => formatNumber(value as number)} />
        <Legend />
      </PieChart>
    </LienzoGrafico>
  );
}

export function TecnologiasGeoBarChart({ data, techs }: { data: Record<string, number | string>[]; techs: string[] }) {
  return (
    <LienzoGrafico alto={Math.max(360, data.length * 34)}>
      <BarChart accessibilityLayer data={data} layout="vertical" margin={{ left: 90 }}>
        <CartesianGrid />
        <XAxis type="number" tick={{ fontSize: 11 }} />
        <YAxis dataKey="ccaa" type="category" width={84} tick={{ fontSize: 10 }} />
        <Tooltip formatter={(v, name) => [formatNumber(v as number), name as string]} />
        <Legend />
        {techs.map((tech, idx) => (
          <Bar key={tech} dataKey={tech} name={tech} fill={getSeriesColor(idx)} />
        ))}
      </BarChart>
    </LienzoGrafico>
  );
}
