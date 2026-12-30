"use client";

/**
 * Los dos gráficos de Tendencias CPV: el multilínea de importe por periodo (con
 * el botón que abre la previsión) y la previsión, de un CPV pintado o del
 * mercado entero, rotulada con el ámbito que declara la API.
 */

import type { ReactNode } from "react";
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { ChartErrorBoundary } from "@/components/charts/chart-error-boundary";
import { Panel, PanelEmpty, PanelLoading, PanelTitle } from "@/components/console/panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { getSeriesColor } from "@/lib/chart-colors";
import { formatCurrency, formatNumber, formatCompactCurrency, formatMonth } from "@/lib/utils";

import type { ForecastRow } from "../_hooks/forecast-series";
import type { CpvChartRow, CpvSeries } from "../_hooks/use-tendencias-cpv-view";
import { GraficoPrevision } from "./grafico-prevision";

const VACIO_CPV = "Ningún CPV con licitaciones en el ámbito actual. Amplía las fechas o quita filtros.";

export function TendenciasCpvSeries({
  allCpvs,
  effectiveCpvs,
  data,
  showForecast,
  onToggleForecast,
  isLoading,
  children,
}: {
  /** El selector de CPV, que hace de leyenda encima del gráfico. */
  children?: ReactNode;
  allCpvs: CpvSeries[];
  effectiveCpvs: Set<string>;
  data: CpvChartRow[];
  showForecast: boolean;
  onToggleForecast: () => void;
  isLoading: boolean;
}) {
  return (
    <Panel>
      <PanelTitle
        title="Importe por periodo"
        hint={effectiveCpvs.size > 0 ? `${formatNumber(effectiveCpvs.size)} CPV` : undefined}
        actions={
          <Button
            variant={showForecast ? "secondary" : "outline"}
            size="sm"
            aria-pressed={showForecast}
            onClick={onToggleForecast}
          >
            Previsión
          </Button>
        }
      />
      {children}
      {isLoading ? (
        <PanelLoading height={350} />
      ) : data.length > 0 ? (
        <ChartErrorBoundary>
          <ResponsiveContainer width="100%" height={350}>
            <LineChart accessibilityLayer data={data} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
              <CartesianGrid vertical={false} />
              <XAxis dataKey="period" tickFormatter={(m: string) => formatMonth(m, true)} minTickGap={16} />
              <YAxis width={80} tickFormatter={(v: number) => formatCompactCurrency(v)} />
              <Tooltip formatter={(value) => formatCurrency(value as number)} />
              {allCpvs
                .filter((c) => effectiveCpvs.has(c.cpv))
                .map((c) => (
                  <Line
                    key={c.cpv}
                    type="monotone"
                    dataKey={c.cpv}
                    stroke={getSeriesColor(allCpvs.indexOf(c))}
                    strokeWidth={2}
                    dot={{ r: 2 }}
                    activeDot={{ r: 4 }}
                    name={c.label || c.cpv}
                  />
                ))}
            </LineChart>
          </ResponsiveContainer>
        </ChartErrorBoundary>
      ) : (
        <PanelEmpty title="Sin serie" hint={VACIO_CPV} height={350} />
      )}
    </Panel>
  );
}

export function TendenciasCpvForecast({
  data,
  cpv,
  cpvRespuesta,
  opciones,
  onCpvChange,
  isLoading,
}: {
  data: ForecastRow[];
  /** CPV pedido; `null` = mercado entero. */
  cpv: string | null;
  /** CPV que declara la respuesta: es el que se rotula, no el que se creía pedir. */
  cpvRespuesta: string | null;
  opciones: CpvSeries[];
  onCpvChange: (cpv: string | null) => void;
  isLoading: boolean;
}) {
  const esGlobal = cpvRespuesta == null;
  const etiquetaCpv = opciones.find((o) => o.cpv === cpvRespuesta)?.label ?? cpvRespuesta;
  return (
    <Panel>
      <PanelTitle
        title="Previsión de licitaciones a 6 meses"
        className="mb-1"
        actions={
          <>
            <Badge variant="outline" size="sm">
              {esGlobal ? "Todo el mercado" : `CPV ${cpvRespuesta}`}
            </Badge>
            <label className="text-tf-meta flex items-center gap-2">
              <span className="text-muted-foreground">Prever</span>
              <select
                className="border-divider bg-card text-tf-meta h-8 rounded-md border px-2 md:h-7"
                value={cpv ?? ""}
                onChange={(e) => onCpvChange(e.target.value === "" ? null : e.target.value)}
              >
                {opciones.map((o) => (
                  <option key={o.cpv} value={o.cpv}>
                    {o.cpv}
                    {o.label && o.label !== o.cpv ? ` — ${o.label}` : ""}
                  </option>
                ))}
                <option value="">Mercado entero</option>
              </select>
            </label>
          </>
        }
      />
      <p className="text-tf-meta text-muted-foreground mb-3">
        {esGlobal ? (
          <>
            Estimación del volumen de <strong className="text-foreground font-semibold">todo el mercado</strong>, no de
            un CPV concreto.
          </>
        ) : (
          <>
            Estimación de las licitaciones del CPV{" "}
            <strong className="text-foreground font-semibold">{etiquetaCpv}</strong>, sobre su propia serie mensual.
          </>
        )}
      </p>
      {isLoading ? (
        <PanelLoading height={300} />
      ) : data.length > 0 ? (
        <GraficoPrevision data={data} />
      ) : (
        <PanelEmpty
          title="Sin previsión"
          hint="La serie de este CPV es demasiado corta para prever. Prueba con otro o con el mercado entero."
          height={300}
        />
      )}
    </Panel>
  );
}
