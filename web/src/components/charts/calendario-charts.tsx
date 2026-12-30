"use client";

import { BarChart, Bar, XAxis, YAxis, CartesianGrid, LabelList, Tooltip, ResponsiveContainer } from "recharts";
import { ROTULO_BARRA } from "@/components/charts/barras-ranking";
import { ChartErrorBoundary } from "@/components/charts/chart-error-boundary";
import { ROTULO_DATO } from "@/components/console/panel";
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

/** El mismo en los dos gráficos del mes: así sus columnas caen a plomo. */
const ANCHO_EJE = 60;
const MARGEN = { top: 8, right: 4, bottom: 0, left: 0 };

/* ── Exported chart components ─────────────────────────────────── */

/** Recuento e importe, uno encima del otro y con los mismos meses: dos escalas no caben en un eje. */
export function CalendarioMonthlyChart({
  data,
  etiqueta = "Publicaciones",
}: {
  data: MonthlyEntry[];
  etiqueta?: string;
}) {
  return (
    <ChartErrorBoundary>
      <p className={ROTULO_DATO}>{etiqueta}</p>
      <ResponsiveContainer width="100%" height={140}>
        <BarChart accessibilityLayer data={data} syncId="calendario-mes" margin={MARGEN}>
          <CartesianGrid vertical={false} />
          <XAxis dataKey="mes" hide />
          <YAxis width={ANCHO_EJE} allowDecimals={false} tickCount={4} tickFormatter={(v: number) => formatNumber(v)} />
          <Tooltip formatter={(value) => formatNumber(Number(value ?? 0))} />
          <Bar dataKey="count" fill={SERIE_PRINCIPAL} maxBarSize={24} radius={[4, 4, 0, 0]} name={etiqueta} />
        </BarChart>
      </ResponsiveContainer>
      <p className={`${ROTULO_DATO} mt-4`}>Importe</p>
      <ResponsiveContainer width="100%" height={164}>
        <BarChart accessibilityLayer data={data} syncId="calendario-mes" margin={MARGEN}>
          <CartesianGrid vertical={false} />
          <XAxis dataKey="mes" tickFormatter={(m: string) => formatMonth(m, true)} minTickGap={8} />
          <YAxis width={ANCHO_EJE} tickCount={4} tickFormatter={(v: number) => formatCompactCurrency(v)} />
          <Tooltip formatter={(value) => formatCurrency(Number(value ?? 0))} />
          <Bar dataKey="importe" fill={SERIES_SOBRIAS[2]} maxBarSize={24} radius={[4, 4, 0, 0]} name="Importe" />
        </BarChart>
      </ResponsiveContainer>
    </ChartErrorBoundary>
  );
}

export function CalendarioDowChart({ data }: { data: DowEntry[] }) {
  return (
    <ChartErrorBoundary>
      <ResponsiveContainer width="100%" height={340}>
        <BarChart accessibilityLayer data={data} margin={{ top: 20, right: 0, bottom: 0, left: 0 }}>
          <XAxis dataKey="dia" interval={0} />
          <YAxis hide />
          <Tooltip formatter={(value) => formatNumber(Number(value ?? 0))} />
          <Bar dataKey="promedio" fill={SERIE_PRINCIPAL} maxBarSize={24} radius={[4, 4, 0, 0]} name="Media diaria">
            <LabelList dataKey="promedio" position="top" formatter={(v) => formatNumber(Number(v))} {...ROTULO_BARRA} />
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </ChartErrorBoundary>
  );
}
