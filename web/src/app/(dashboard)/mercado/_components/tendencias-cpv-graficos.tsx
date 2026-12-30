"use client";

/**
 * Los dos gráficos de Tendencias CPV: el multilínea de importe por periodo (con
 * el botón que abre la previsión) y la previsión, de un CPV pintado o del
 * mercado entero, rotulada con el ámbito que declara la API.
 */

import type { ReactNode } from "react";
import { CartesianGrid, Line, LineChart, Tooltip, XAxis, YAxis } from "recharts";

import { LienzoGrafico } from "@/components/charts/lienzo-grafico";
import { Panel, PanelTitle } from "@/components/console/panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { getSeriesColor } from "@/lib/chart-colors";
import { formatCurrency, formatNumber, formatCompactCurrency, formatMonth } from "@/lib/utils";

import type { ForecastRow } from "../_hooks/forecast-series";
import { nombreCpv, type CpvChartRow, type CpvSeries } from "../_hooks/use-tendencias-cpv-view";
import { CuerpoGrafico } from "./cuerpo-grafico";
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
      <CuerpoGrafico alto={350} isLoading={isLoading} vacio={!data.length} titulo="Sin serie" hint={VACIO_CPV}>
        <LienzoGrafico alto={350}>
          <LineChart accessibilityLayer data={data} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
            <CartesianGrid vertical={false} />
            <XAxis dataKey="period" tickFormatter={(m: string) => formatMonth(m, true)} minTickGap={16} />
            <YAxis width={80} tickFormatter={(v: number) => formatCompactCurrency(v)} />
            <Tooltip
              labelFormatter={(m) => formatMonth(String(m), true)}
              formatter={(value) => formatCurrency(value as number)}
            />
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
                  name={nombreCpv(c) ? `${nombreCpv(c)} (${c.cpv})` : c.cpv}
                />
              ))}
          </LineChart>
        </LienzoGrafico>
      </CuerpoGrafico>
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
      <CuerpoGrafico
        alto={300}
        isLoading={isLoading}
        vacio={!data.length}
        titulo="Sin previsión"
        hint="La serie de este CPV es demasiado corta para prever. Prueba con otro o con el mercado entero."
      >
        <GraficoPrevision data={data} />
      </CuerpoGrafico>
    </Panel>
  );
}
