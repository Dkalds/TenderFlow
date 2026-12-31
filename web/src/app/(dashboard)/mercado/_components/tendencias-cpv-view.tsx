"use client";

/**
 * Vista compartida por la ruta `/tendencias-cpv` y por `?vista=cpv` del espacio
 * Mercado. Ver la nota en `tendencias-view.tsx` sobre por qué el cuerpo no vive
 * en el `page.tsx` de la ruta.
 */

import { PanelError } from "@/components/console/panel";

import { useTendenciasCpvView } from "../_hooks/use-tendencias-cpv-view";
import { TendenciasCpvForecast, TendenciasCpvSeries } from "./tendencias-cpv-graficos";
import { TendenciasCpvSelector } from "./tendencias-cpv-selector";
import { TendenciasCpvTabla } from "./tendencias-cpv-tabla";
import { TitularVista } from "./titular-vista";
import { titularCpv } from "./titulares";

export default function TendenciasCpvView() {
  const {
    allCpvs,
    topCpvs,
    effectiveCpvs,
    toggleCpv,
    chartData,
    forecastData,
    forecastLoading,
    forecastCpv,
    forecastCpvRespuesta,
    forecastCpvOptions,
    setForecastCpv,
    showForecast,
    setShowForecast,
    cpvTableData,
    isLoading,
    error,
    refetch,
  } = useTendenciasCpvView();

  if (error) {
    return <PanelError title="No se pudieron cargar las tendencias por CPV" error={error} onRetry={refetch} />;
  }

  return (
    <div className="space-y-4">
      <TitularVista
        titular={isLoading ? null : titularCpv(topCpvs[0], cpvTableData[0]?.label)}
        pregunta="Cómo evoluciona el importe de cada CPV"
      />

      <TendenciasCpvSeries
        allCpvs={allCpvs}
        effectiveCpvs={effectiveCpvs}
        data={chartData}
        showForecast={showForecast}
        onToggleForecast={() => setShowForecast((f) => !f)}
        isLoading={isLoading}
      >
        <TendenciasCpvSelector
          allCpvs={allCpvs}
          effectiveCpvs={effectiveCpvs}
          onToggle={toggleCpv}
          isLoading={isLoading}
        />
      </TendenciasCpvSeries>

      {showForecast && (
        <TendenciasCpvForecast
          data={forecastData}
          cpv={forecastCpv}
          cpvRespuesta={forecastCpvRespuesta}
          opciones={forecastCpvOptions}
          onCpvChange={setForecastCpv}
          isLoading={forecastLoading}
        />
      )}

      <TendenciasCpvTabla
        filas={cpvTableData}
        effectiveCpvs={effectiveCpvs}
        onToggle={toggleCpv}
        isLoading={isLoading}
      />
    </div>
  );
}
