"use client";

/**
 * Los cuatro gráficos de la serie mensual de Tendencias: volumen por mes,
 * importe acumulado, el waterfall de variación y el histograma de importes.
 *
 * El waterfall se carga bajo demanda (`ssr: false`): mide el ancho del
 * contenedor para repartir las barras, así que en servidor no tiene nada que
 * medir.
 */

import dynamic from "next/dynamic";
import { useRouter } from "next/navigation";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  LabelList,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { ROTULO_BARRA } from "@/components/charts/barras-ranking";
import { ChartErrorBoundary } from "@/components/charts/chart-error-boundary";
import { Panel, PanelEmpty, PanelLoading, PanelTitle } from "@/components/console/panel";
import { SERIE_PRINCIPAL } from "@/lib/chart-colors";
import { useScopedHref } from "@/lib/filters";
import { formatCurrency, formatNumber, formatCompactCurrency, formatMonth } from "@/lib/utils";
import type { TrendPoint } from "@/lib/api-types";

import { mesHref, type CumulativePoint, type HistogramBin, type WaterfallPoint } from "../_hooks/use-tendencias-view";

const WaterfallChart = dynamic(
  () => import("@/components/charts/waterfall-chart").then((m) => ({ default: m.WaterfallChart })),
  { ssr: false, loading: () => <PanelLoading height={260} /> },
);

const VACIO_SERIE = "Ninguna licitación publicada en el ámbito actual. Amplía las fechas o quita filtros.";

export function TendenciasVolumen({ series, isLoading }: { series: TrendPoint[]; isLoading: boolean }) {
  // Drill-down (RFC ux-tendencias #3): la barra de un mes abre el listado de
  // lo publicado ese mes, con el resto del ámbito activo. El camino de
  // teclado equivalente son las cabeceras de mes del heatmap Mes×Estado.
  const router = useRouter();
  const scopedHref = useScopedHref();
  const abrirMes = (dato: unknown) => {
    const periodo = (dato as { payload?: TrendPoint } | undefined)?.payload?.period;
    if (periodo && /^\d{4}-\d{2}$/.test(periodo)) router.push(scopedHref(mesHref(periodo)));
  };
  return (
    <Panel className="min-w-0 lg:col-span-2">
      <PanelTitle title="Licitaciones por mes" hint="Pulsa una barra para ver las de ese mes" />
      {isLoading ? (
        <PanelLoading height={340} />
      ) : series.length > 0 ? (
        <ChartErrorBoundary>
          <ResponsiveContainer width="100%" height={340}>
            <BarChart accessibilityLayer data={series} margin={{ top: 8, right: 4, bottom: 0, left: 0 }}>
              <CartesianGrid vertical={false} />
              <XAxis dataKey="period" tickFormatter={(p: string) => formatMonth(p, true)} minTickGap={16} />
              <YAxis width={44} tickFormatter={(v: number) => formatNumber(v)} allowDecimals={false} />
              <Tooltip formatter={(value) => [formatNumber(value as number), "Licitaciones"]} />
              <Bar
                dataKey="count"
                fill={SERIE_PRINCIPAL}
                maxBarSize={28}
                radius={[4, 4, 0, 0]}
                name="Licitaciones"
                className="cursor-pointer"
                onClick={abrirMes}
              />
            </BarChart>
          </ResponsiveContainer>
        </ChartErrorBoundary>
      ) : (
        <PanelEmpty title="Sin licitaciones" hint={VACIO_SERIE} height={340} />
      )}
    </Panel>
  );
}

export function TendenciasAcumulado({ data, isLoading }: { data: CumulativePoint[]; isLoading: boolean }) {
  return (
    <Panel className="min-w-0">
      <PanelTitle title="Importe acumulado" />
      {isLoading ? (
        <PanelLoading height={260} />
      ) : data.length > 0 ? (
        <ChartErrorBoundary>
          <ResponsiveContainer width="100%" height={260}>
            <AreaChart accessibilityLayer data={data} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
              <CartesianGrid vertical={false} />
              <XAxis dataKey="period" tickFormatter={(p: string) => formatMonth(p, true)} minTickGap={16} />
              {/* 80 px: con 64, «1,6 mil M €» perdía el primer dígito. */}
              <YAxis width={80} tickFormatter={(v: number) => formatCompactCurrency(v)} />
              <Tooltip formatter={(value) => [formatCurrency(value as number), "Acumulado"]} />
              <Area
                type="monotone"
                dataKey="importe_acumulado"
                stroke={SERIE_PRINCIPAL}
                strokeWidth={2}
                fill={SERIE_PRINCIPAL}
                fillOpacity={0.12}
                name="Importe acumulado"
              />
            </AreaChart>
          </ResponsiveContainer>
        </ChartErrorBoundary>
      ) : (
        <PanelEmpty title="Sin importes" hint={VACIO_SERIE} height={260} />
      )}
    </Panel>
  );
}

/** Variación del NÚMERO de licitaciones de un mes al siguiente (no del importe). */
export function TendenciasWaterfall({ data }: { data: WaterfallPoint[] }) {
  return (
    <Panel className="min-w-0">
      <PanelTitle title="Cambio de un mes a otro" className="mb-1" />
      <p className="text-tf-meta text-muted-foreground mb-3">Licitaciones: en verde sube, en gris baja</p>
      <WaterfallChart data={data} height={260} aria-label="Variación mensual del número de licitaciones" />
    </Panel>
  );
}

/**
 * Cuántas licitaciones hay en cada tramo. La cifra va escrita al final de cada
 * barra, así que un tramo pequeño se lee sin recurrir a una escala logarítmica
 * (que además no puede dibujar los tramos a cero).
 */
export function TendenciasHistograma({ bins }: { bins: HistogramBin[] }) {
  const mayor = Math.max(...bins.map((b) => b.count));
  return (
    <Panel className="min-w-0">
      <PanelTitle title="Por tramo de importe" hint="Nº de licitaciones" />
      <ChartErrorBoundary>
        <ResponsiveContainer width="100%" height={340}>
          <BarChart
            accessibilityLayer
            data={bins}
            layout="vertical"
            margin={{ top: 0, right: 48, bottom: 0, left: 0 }}
            barCategoryGap="28%"
          >
            <YAxis dataKey="bin_label" type="category" interval={0} width={76} />
            <XAxis type="number" hide domain={[0, "dataMax"]} />
            <Tooltip formatter={(value) => [formatNumber(value as number), "Licitaciones"]} />
            <Bar dataKey="count" maxBarSize={24} radius={[0, 4, 4, 0]}>
              {bins.map((bin) => (
                <Cell key={bin.bin_label} fill={SERIE_PRINCIPAL} fillOpacity={bin.count === mayor ? 1 : 0.55} />
              ))}
              <LabelList
                dataKey="count"
                position="right"
                formatter={(v) => formatNumber(Number(v))}
                {...ROTULO_BARRA}
              />
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </ChartErrorBoundary>
    </Panel>
  );
}
