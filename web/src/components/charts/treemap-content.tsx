"use client";

import { getSeriesColor } from "@/lib/chart-colors";
import { formatCurrency } from "@/lib/utils";

/** Por debajo de este tamaño la celda no se dibuja: no cabe el nombre. */
const ANCHO_MINIMO = 35;
const ALTO_MINIMO = 22;
const LETRA = 10;

/** Una celda del treemap de importes. Recharts la clona con las medidas y el dato: por eso todo es opcional. */
export function TreemapContent({
  x = 0,
  y = 0,
  width = 0,
  height = 0,
  name = "",
  value = 0,
  index = 0,
}: {
  x?: number;
  y?: number;
  width?: number;
  height?: number;
  name?: string;
  value?: number;
  index?: number;
}) {
  if (width < ANCHO_MINIMO || height < ALTO_MINIMO) return null;
  const caben = width / (LETRA * 0.6);
  return (
    <g>
      <rect x={x} y={y} width={width} height={height} fill={getSeriesColor(index)} rx={3} opacity={0.85} />
      {/* Texto claro sobre las series del tema claro (saturadas y oscuras) y
          oscuro sobre las del tema oscuro, que son claras: el blanco fijo daba
          ~1,6:1 sobre `--chart-3` en oscuro. */}
      <text x={x + 6} y={y + 16} className="fill-card dark:fill-background" fontSize={LETRA} fontWeight={600}>
        {name.length > caben ? `${name.slice(0, Math.floor(caben))}…` : name}
      </text>
      {height > ALTO_MINIMO + 14 && (
        <text x={x + 6} y={y + 30} className="fill-card dark:fill-background" fontSize={9} opacity={0.8}>
          {formatCurrency(value)}
        </text>
      )}
    </g>
  );
}
