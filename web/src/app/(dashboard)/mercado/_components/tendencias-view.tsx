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
import { TendenciasDispersion } from "./tendencias-dispersion";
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
import { detalleTiempo, titularTiempo } from "./titulares";

export default function TendenciasView() {
  const {
    series,
    mesPico,
    waterfall,
    histBins,
    cumulativeData,
    heatmapData,
    totalCount,
    totalImporte,
    yoyCount,
    yoyImporte,
    fuentesComparadas,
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
        titular={isLoading ? null : titularTiempo(yoyCount)}
        pregunta="Cuándo se licita en el ámbito actual"
        detalle={isLoading || yoyCount == null ? undefined : detalleTiempo(fuentesComparadas)}
      />

      <TendenciasKpis
        totalCount={totalCount}
        totalImporte={totalImporte}
        yoyImporte={yoyImporte}
        mesPico={mesPico}
        isLoading={isLoading}
      />

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <TendenciasVolumen series={series} isLoading={isLoading} />
        {histBins.length > 0 && <TendenciasHistograma bins={histBins} />}
      </div>

      <TendenciasHeatmap heatmapData={heatmapData} isLoading={isLoading} />

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <TendenciasAcumulado data={cumulativeData} isLoading={isLoading} />
        {waterfall.length > 0 && <TendenciasWaterfall data={waterfall} />}
      </div>

      <TendenciasForecast
        forecast={forecast}
        data={forecastData}
        metric={forecastMetric}
        onMetricChange={setForecastMetric}
        isLoading={forecastLoading}
      />

      <TendenciasDispersion />
    </div>
  );
}
