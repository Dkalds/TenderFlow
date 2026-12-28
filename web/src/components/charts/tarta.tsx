"use client";

import { Cell, Legend, Pie, PieChart, Tooltip } from "recharts";
import { LienzoGrafico } from "@/components/charts/lienzo-grafico";
import { getSeriesColor } from "@/lib/chart-colors";
import { chartClickField } from "@/lib/chart-interaction";
import { formatPercent } from "@/lib/utils";

/** El reparto de una medida entre categorías, con el nombre y el porcentaje junto a cada porción. */
export function Tarta<T extends object>({
  data,
  medida,
  nombre,
  formato,
  radioInterior = 0,
  onSelect,
}: {
  data: T[];
  medida: keyof T & string;
  nombre: keyof T & string;
  formato: (valor: number) => string;
  radioInterior?: number;
  onSelect?: (nombre: string) => void;
}) {
  return (
    <LienzoGrafico alto={400}>
      <PieChart className={onSelect ? "cursor-pointer" : undefined}>
        <Pie
          data={data}
          dataKey={medida}
          nameKey={nombre}
          cx="50%"
          cy="50%"
          innerRadius={radioInterior}
          outerRadius={140}
          onClick={(entry) => {
            const elegido = chartClickField(entry, nombre);
            if (elegido) onSelect?.(elegido);
          }}
          label={({ name, percent }: { name?: string; percent?: number }) =>
            `${name ?? ""} (${formatPercent((percent ?? 0) * 100)})`
          }
          labelLine={{ strokeWidth: 1 }}
        >
          {data.map((_, idx) => (
            <Cell key={idx} fill={getSeriesColor(idx)} />
          ))}
        </Pie>
        <Tooltip formatter={(value) => formato(value as number)} />
        <Legend />
      </PieChart>
    </LienzoGrafico>
  );
}
