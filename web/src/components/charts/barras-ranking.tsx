"use client";

import { useState } from "react";
import { Bar, BarChart, Cell, LabelList, ResponsiveContainer, Text, Tooltip, XAxis, YAxis } from "recharts";
import { ChartErrorBoundary } from "@/components/charts/chart-error-boundary";
import { SERIE_PRINCIPAL } from "@/lib/chart-colors";
import { chartClickField } from "@/lib/chart-interaction";

/** La cifra escrita junto a su barra: en tinta, no en el color de la serie. */
const ROTULO_BARRA = { fill: "hsl(var(--foreground))", fontSize: 12 } as const;

/** Ancho medio de una letra a 12 px, para saber cuánta columna pide el nombre más largo. */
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
  /** Lo mínimo que ocupa la columna de nombres, que van en dos líneas como mucho. */
  anchoCategoria?: number;
  altoFila?: number;
  onSelect?: (categoria: string) => void;
}) {
  const mayor = Math.max(...data.map((fila) => Number(fila[valor])));
  const [anchoPanel, setAnchoPanel] = useState(0);
  // En un panel ancho la columna crece hasta un cuarto de él, si algún nombre lo pide.
  const masLargo = Math.max(...data.map((fila) => String(fila[categoria]).length));
  const anchoNombre = Math.max(anchoCategoria, Math.min(masLargo * ANCHO_LETRA + 8, anchoPanel / 4));
  return (
    <ChartErrorBoundary>
      <ResponsiveContainer width="100%" height={data.length * altoFila + 8} onResize={setAnchoPanel}>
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
            width={anchoNombre}
            // `fontSize` en `style`: es con lo que Recharts mide dónde partir la línea.
            tick={({ payload, padding: _padding, tickFormatter: _formatter, visibleTicksCount: _ticks, ...tick }) => (
              <Text {...tick} width={anchoNombre - 8} maxLines={2} style={{ fontSize: "var(--text-tf-micro)" }}>
                {payload.value}
              </Text>
            )}
          />
          <Tooltip
            cursor={{ fill: "hsl(var(--primary) / 0.06)" }}
            formatter={(v, _nombre, entrada) => [detalle ? detalle(entrada.payload as T) : formato(Number(v)), serie]}
          />
          <Bar
            dataKey={valor as string}
            isAnimationActive={false}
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
