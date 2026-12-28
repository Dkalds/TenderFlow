"use client";

/**
 * Previsión de volumen a seis meses, con el conmutador cantidad/importe.
 *
 * La banda sombreada se rotula con el modelo y los sigmas que publica el
 * backend porque NO es un intervalo de confianza; el texto lo explica en la
 * propia tarjeta.
 */

import { Panel, PanelTitle, Segmented } from "@/components/console/panel";
import { formatCurrency, formatNumber } from "@/lib/utils";

import { modeloLabel, type ForecastResponse, type ForecastRow } from "../_hooks/forecast-series";
import type { ForecastMetric } from "../_hooks/use-tendencias-view";
import { CuerpoGrafico } from "./cuerpo-grafico";
import { GraficoPrevision } from "./grafico-prevision";

const METRICAS: { value: ForecastMetric; label: string }[] = [
  { value: "count", label: "Licitaciones" },
  { value: "sum", label: "Importe" },
];

export function TendenciasForecast({
  forecast,
  data,
  metric,
  onMetricChange,
  isLoading,
}: {
  /** Respuesta cruda: de ella salen el modelo y los sigmas que se rotulan. */
  forecast: ForecastResponse | undefined;
  data: ForecastRow[];
  metric: ForecastMetric;
  onMetricChange: (metric: ForecastMetric) => void;
  isLoading: boolean;
}) {
  const modelo = modeloLabel(forecast?.modelo);
  return (
    <Panel>
      <PanelTitle
        title="Previsión a 6 meses"
        className="mb-1"
        actions={
          <Segmented value={metric} onChange={onMetricChange} options={METRICAS} aria-label="Métrica de la previsión" />
        }
      />
      {/*
        La banda sombreada NO es un intervalo de confianza: es ±Nσ de toda
        la serie histórica, el MISMO valor para los seis horizontes (un IC
        real se ensancha con el horizonte). Los sigmas y el modelo los
        publica el backend — rotularlos aquí evita que el gráfico se lea
        como una incertidumbre estimada que nadie estimó.
      */}
      <p className="text-tf-meta text-muted-foreground mb-3">
        Estimación.{" "}
        {forecast?.banda_sigmas != null
          ? `La banda sombreada es aproximada (±${formatNumber(forecast.banda_sigmas)}σ de la serie histórica) y no se ensancha con el horizonte: no es un intervalo de confianza.`
          : "La banda sombreada es aproximada y no se ensancha con el horizonte: no es un intervalo de confianza."}
        {modelo ? ` Modelo: ${modelo}.` : ""}
      </p>
      <CuerpoGrafico
        alto={350}
        isLoading={isLoading}
        vacio={!data.length}
        titulo="Sin previsión"
        hint="La serie del ámbito actual es demasiado corta para prever. Amplía las fechas."
      >
        <GraficoPrevision data={data} alto={350} formato={metric === "sum" ? formatCurrency : formatNumber} />
      </CuerpoGrafico>
    </Panel>
  );
}
