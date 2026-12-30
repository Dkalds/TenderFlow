"use client";

import { Bar, BarChart, Cell, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { ChartErrorBoundary } from "@/components/charts/chart-error-boundary";
import { SERIE_PRINCIPAL } from "@/lib/chart-colors";
import { chartClickField } from "@/lib/chart-interaction";

/** La cifra escrita junto a su barra: en tinta, no en el color de la serie. */
export const ROTULO_BARRA = { fill: "hsl(var(--foreground))", fontSize: 12 } as const;

/** Ancho medio de una letra a 12 px, para recortar el nombre a lo que cabe en su columna. */
const ANCHO_LETRA = 6.5;

/**
 * Las barras horizontales de la casa: nombre a la izquierda, cifra al final de
 * la barra y ningún eje de valores, que repetiría lo que la cifra ya dice. Un
 * solo color, con la mayor a plena intensidad: el orden lo da la posición.
 */
export function BarrasRanking<T extends object>({
  data,
  categoria,
  valor,
  formato,
  /** Lo que dice el tooltip; por defecto, la misma cifra de la barra. */
  detalle,
  serie,
  anchoCategoria = 120,
  altoFila = 30,
  onSelect,
}: {
  data: T[];
  categoria: keyof T & string;
  valor: keyof T & string;
  formato: (valor: number) => string;
  detalle?: (fila: T) => string;
  /** Nombre de la magnitud en el tooltip. */
  serie: string;
  anchoCategoria?: number;
  altoFila?: number;
  onSelect?: (categoria: string) => void;
}) {
  const mayor = Math.max(...data.map((fila) => Number(fila[valor])));
  const letras = Math.floor(anchoCategoria / ANCHO_LETRA);
  return (
    <ChartErrorBoundary>
      <ResponsiveContainer width="100%" height={data.length * altoFila + 8}>
        <BarChart
          accessibilityLayer
          data={data}
          layout="vertical"
          margin={{ top: 0, right: 64, bottom: 0, left: 0 }}
          className={onSelect ? "cursor-pointer" : undefined}
        >
          <XAxis type="number" hide domain={[0, "dataMax"]} />
          <YAxis
            dataKey={categoria as string}
            type="category"
            interval={0}
            width={anchoCategoria}
            tickFormatter={(v: string) => (v.length > letras ? `${v.slice(0, letras - 1)}…` : v)}
          />
          <Tooltip
            cursor={{ fill: "hsl(var(--primary) / 0.06)" }}
            formatter={(v, _nombre, entrada) => [detalle ? detalle(entrada.payload as T) : formato(Number(v)), serie]}
          />
          <Bar
            dataKey={valor as string}
            maxBarSize={20}
            radius={[0, 4, 4, 0]}
            onClick={(fila) => {
              const elegida = onSelect && chartClickField(fila, categoria);
              if (elegida) onSelect(elegida);
            }}
          >
            {data.map((fila, i) => (
              <Cell key={i} fill={SERIE_PRINCIPAL} fillOpacity={Number(fila[valor]) === mayor ? 1 : 0.55} />
            ))}
            <LabelList
              dataKey={valor as string}
              position="right"
              formatter={(v) => formato(Number(v))}
              {...ROTULO_BARRA}
            />
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </ChartErrorBoundary>
  );
}
