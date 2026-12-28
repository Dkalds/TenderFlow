"use client";

/**
 * Los cinco gráficos de Tecnologías: la evolución mensual (con su conmutador
 * conteo/importe), las dos barras complementarias —volumen coloreado por
 * importe e importe coloreado por volumen— y el par donut + distribución
 * geográfica.
 */

import dynamic from "next/dynamic";

import { Panel, PanelLoading, PanelTitle, Segmented } from "@/components/console/panel";

import type { BarItem, TecnologiaItem, TrendMetric } from "../_hooks/use-tecnologias-view";
import { CuerpoGrafico } from "./cuerpo-grafico";

const TecnologiasEvolutionChart = dynamic(
  () => import("@/components/charts/tecnologias-charts").then((m) => ({ default: m.TecnologiasEvolutionChart })),
  { ssr: false, loading: () => <PanelLoading height={340} /> },
);
const TecnologiasBarChart = dynamic(
  () => import("@/components/charts/tecnologias-charts").then((m) => ({ default: m.TecnologiasBarChart })),
  { ssr: false, loading: () => <PanelLoading height={420} /> },
);
const TecnologiasDonutChart = dynamic(
  () => import("@/components/charts/tecnologias-charts").then((m) => ({ default: m.TecnologiasDonutChart })),
  { ssr: false, loading: () => <PanelLoading height={400} /> },
);
const TecnologiasGeoBarChart = dynamic(
  () => import("@/components/charts/tecnologias-charts").then((m) => ({ default: m.TecnologiasGeoBarChart })),
  { ssr: false, loading: () => <PanelLoading height={400} /> },
);

const VACIO = "Ninguna licitación del ámbito actual tiene tecnología identificada.";

const METRICAS: { value: TrendMetric; label: string }[] = [
  { value: "count", label: "Licitaciones" },
  { value: "importe", label: "Importe" },
];

export function TecnologiasEvolucion({
  data,
  techs,
  trendMetric,
  onTrendMetricChange,
  isLoading,
}: {
  data: Record<string, number | string>[];
  techs: string[];
  trendMetric: TrendMetric;
  onTrendMetricChange: (metric: TrendMetric) => void;
  isLoading: boolean;
}) {
  const vacio = !data.length || !techs.length;
  return (
    <Panel>
      <PanelTitle
        title="Evolución mensual por tecnología"
        actions={
          <Segmented
            value={trendMetric}
            onChange={onTrendMetricChange}
            options={METRICAS}
            aria-label="Métrica de la evolución"
          />
        }
      />
      <CuerpoGrafico alto={340} isLoading={isLoading} vacio={vacio} titulo="Sin evolución" hint={VACIO}>
        <TecnologiasEvolutionChart data={data} techs={techs} trendMetric={trendMetric} />
      </CuerpoGrafico>
    </Panel>
  );
}

export function TecnologiasBarras({
  volumeBar,
  importeBar,
  isLoading,
}: {
  volumeBar: BarItem[];
  importeBar: BarItem[];
  isLoading: boolean;
}) {
  const estado = { alto: 420, isLoading, titulo: "Ninguna tecnología", hint: VACIO } as const;
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Panel>
        <PanelTitle title="Licitaciones por tecnología" hint="El color indica el importe" />
        <CuerpoGrafico {...estado} vacio={!volumeBar.length}>
          <TecnologiasBarChart data={volumeBar} metrica="count" />
        </CuerpoGrafico>
      </Panel>

      <Panel>
        <PanelTitle title="Importe por tecnología" hint="El color indica el número de licitaciones" />
        <CuerpoGrafico {...estado} vacio={!importeBar.length}>
          <TecnologiasBarChart data={importeBar} metrica="importe" />
        </CuerpoGrafico>
      </Panel>
    </div>
  );
}

export function TecnologiasDistribucion({
  donutData,
  geoData,
  geoTechs,
  isLoading,
}: {
  donutData: TecnologiaItem[];
  geoData: Record<string, number | string>[];
  geoTechs: string[];
  isLoading: boolean;
}) {
  const estado = { alto: 400, isLoading, hint: VACIO } as const;
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Panel>
        <PanelTitle title="Reparto de licitaciones por tecnología" />
        <CuerpoGrafico {...estado} vacio={!donutData.length} titulo="Ninguna tecnología">
          <TecnologiasDonutChart data={donutData} />
        </CuerpoGrafico>
      </Panel>

      <Panel>
        <PanelTitle title="Tecnologías por comunidad autónoma" hint="Las 10 CCAA con más licitaciones" />
        <CuerpoGrafico {...estado} vacio={!geoData.length || !geoTechs.length} titulo="Sin reparto geográfico">
          <TecnologiasGeoBarChart data={geoData} techs={geoTechs} />
        </CuerpoGrafico>
      </Panel>
    </div>
  );
}
