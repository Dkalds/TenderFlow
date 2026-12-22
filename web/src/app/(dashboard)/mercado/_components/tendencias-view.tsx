"use client";

/**
 * Tendencias — el corte temporal del dataset.
 *
 * Vista compartida por la ruta `/tendencias` y por `?vista=tiempo` del espacio
 * Mercado. El cuerpo no vive en el `page.tsx` de la ruta porque el espacio lo
 * montaba importando ese `page.tsx`: cada pantalla era a la vez boundary de
 * ruta y componente, con dos puntos de entrada y dos estados de URL, y Next no
 * podía tratarla como lo primero. Las otras siete vistas de Mercado siguen el
 * mismo reparto; el invariante lo fija `mercado/__tests__/views-shared.test.tsx`.
 */

import { PanelError } from "@/components/console/panel";

import { useTendenciasView } from "../_hooks/use-tendencias-view";
import { TendenciasForecast } from "./tendencias-forecast";
import {
  TendenciasAcumulado,
  TendenciasHistograma,
  TendenciasVolumen,
  TendenciasWaterfall,
} from "./tendencias-graficos";
import { TendenciasHeatmap } from "./tendencias-heatmap";
import { TendenciasKpis } from "./tendencias-kpis";
import { TitularVista } from "./titular-vista";
import { titularTiempo } from "./titulares";

export default function TendenciasView() {
  const {
    series,
    mesPico,
    waterfall,
    histBins,
    useLogScale,
    cumulativeData,
    heatmapData,
    totalCount,
    totalImporte,
    yoyCount,
    yoyImporte,
    forecast,
    forecastData,
    forecastLoading,
    forecastMetric,
    setForecastMetric,
    isLoading,
    error,
    refetch,
  } = useTendenciasView();

  if (error) {
    return <PanelError title="No se pudieron cargar las tendencias" error={error} onRetry={refetch} />;
  }

  return (
    <div className="space-y-4">
      <TitularVista
        nombre="Tendencias"
        titular={isLoading ? null : titularTiempo(yoyCount)}
        pregunta="Cuándo se licita en el ámbito actual"
        detalle={
          isLoading || yoyCount == null
            ? undefined
            : "Últimos 365 días frente a los 365 anteriores. Cuenta también las fuentes añadidas en ese tiempo, como TED: no mide solo el mercado."
        }
      />

      <TendenciasKpis
        totalCount={totalCount}
        totalImporte={totalImporte}
        yoyCount={yoyCount}
        yoyImporte={yoyImporte}
        mesPico={mesPico}
        isLoading={isLoading}
      />

      <TendenciasVolumen series={series} isLoading={isLoading} />

      <TendenciasAcumulado data={cumulativeData} isLoading={isLoading} />

      {waterfall.length > 0 && <TendenciasWaterfall data={waterfall} />}

      {histBins.length > 0 && (
        <TendenciasHistograma bins={histBins} useLogScale={useLogScale} />
      )}

      <TendenciasHeatmap heatmapData={heatmapData} isLoading={isLoading} />

      <TendenciasForecast
        forecast={forecast}
        data={forecastData}
        metric={forecastMetric}
        onMetricChange={setForecastMetric}
        isLoading={forecastLoading}
      />
    </div>
  );
}
