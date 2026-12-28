"use client";

import { BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, Legend, Treemap } from "recharts";
import { LienzoGrafico } from "@/components/charts/lienzo-grafico";
import { Tarta } from "@/components/charts/tarta";
import { TreemapContent } from "@/components/charts/treemap-content";
import { formatNumber } from "@/lib/utils";
import { CHART_SERIES, getSeriesColor } from "@/lib/chart-colors";

/** Una barra: una familia de la taxonomía o un módulo SAP, y sus licitaciones. */
interface CategoriaBarEntry {
  nombre: string;
  count: number;
}

interface TipoPieEntry {
  tipo: string;
  count: number;
  importe: number;
}

interface TreemapEntry {
  name: string;
  size: number;
  [key: string]: string | number;
}

interface TipoEstadoRow {
  tipo: string;
  [estado: string]: number | string;
}

/**
 * Licitaciones por categoría, en barras horizontales. Lo usan las familias
 * (nombres largos: «Infraestructura, cloud y redes») y los módulos SAP (cortos:
 * «FI»), así que el ancho del eje sale del nombre más largo.
 */
export function CategoriasBarChart({ data }: { data: CategoriaBarEntry[] }) {
  const ancho = Math.min(200, Math.max(60, ...data.map((d) => d.nombre.length * 6.5)));
  return (
    <LienzoGrafico alto={Math.max(300, data.length * 30)}>
      <BarChart accessibilityLayer data={data} layout="vertical" margin={{ left: 8 }}>
        <CartesianGrid strokeDasharray="3 3" className="stroke-border" />
        <XAxis type="number" tick={{ fontSize: 11 }} />
        <YAxis dataKey="nombre" type="category" width={ancho} tick={{ fontSize: 11 }} />
        <Tooltip formatter={(value) => [formatNumber(value as number), "Licitaciones"]} />
        <Bar dataKey="count" fill={CHART_SERIES[0]} radius={[0, 4, 4, 0]} />
      </BarChart>
    </LienzoGrafico>
  );
}

export function TiposPieChart({ data }: { data: TipoPieEntry[] }) {
  return <Tarta data={data} medida="count" nombre="tipo" formato={formatNumber} />;
}

/** Importe por categoría (familia, módulo o tipo de proyecto), en treemap. */
export function ImporteTreemap({ data }: { data: TreemapEntry[] }) {
  return (
    <LienzoGrafico alto={350}>
      <Treemap data={data} dataKey="size" nameKey="name" content={<TreemapContent />} />
    </LienzoGrafico>
  );
}

export function TipoEstadoStackedChart({ data, estados }: { data: TipoEstadoRow[]; estados: string[] }) {
  return (
    <LienzoGrafico alto={Math.max(320, data.length * 42)}>
      <BarChart accessibilityLayer data={data} layout="vertical" margin={{ left: 120 }}>
        <CartesianGrid />
        <XAxis type="number" tick={{ fontSize: 11 }} />
        <YAxis dataKey="tipo" type="category" width={110} tick={{ fontSize: 11 }} />
        <Tooltip formatter={(v, name) => [formatNumber(v as number), name as string]} />
        <Legend />
        {estados.map((estado, idx) => (
          <Bar key={estado} dataKey={estado} name={estado} stackId="estado" fill={getSeriesColor(idx)} />
        ))}
      </BarChart>
    </LienzoGrafico>
  );
}
