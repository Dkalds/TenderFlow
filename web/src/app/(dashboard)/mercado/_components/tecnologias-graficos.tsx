"use client";

/**
 * Los gráficos de Tecnologías: cuánto pesa cada una, en licitaciones y en
 * importe, y su evolución mensual (con su conmutador de métrica).
 */

import dynamic from "next/dynamic";

import { Panel, PanelEmpty, PanelLoading, PanelTitle, Segmented } from "@/components/console/panel";
import { formatCompactCurrency, formatCurrency, formatNumber } from "@/lib/utils";

import type { TecnologiaItem, TrendMetric } from "../_hooks/use-tecnologias-view";

const TecnologiasEvolutionChart = dynamic(
  () => import("@/components/charts/tecnologias-charts").then((m) => ({ default: m.TecnologiasEvolutionChart })),
  { ssr: false, loading: () => <PanelLoading height={340} /> },
);
const BarrasTecnologia = dynamic(
  () =>
    import("@/components/charts/barras-ranking").then((m) => ({
      default: m.BarrasRanking<TecnologiaItem>,
    })),
  { ssr: false, loading: () => <PanelLoading height={420} /> },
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
  return (
    <Panel className="min-w-0">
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
      {isLoading ? (
        <PanelLoading height={340} />
      ) : data.length > 0 && techs.length > 0 ? (
        <TecnologiasEvolutionChart data={data} techs={techs} trendMetric={trendMetric} />
      ) : (
        <PanelEmpty title="Sin evolución" hint={VACIO} size="sm" />
      )}
    </Panel>
  );
}

export function TecnologiasBarras({
  volumeBar,
  importeBar,
  isLoading,
}: {
  volumeBar: TecnologiaItem[];
  importeBar: TecnologiaItem[];
  isLoading: boolean;
}) {
  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
      <Panel className="min-w-0">
        <PanelTitle title="Licitaciones por tecnología" />
        {isLoading ? (
          <PanelLoading height={420} />
        ) : volumeBar.length > 0 ? (
          <BarrasTecnologia
            data={volumeBar}
            categoria="tecnologia"
            valor="count"
            serie="Licitaciones"
            formato={formatNumber}
            detalle={(t) => `${formatNumber(t.count)} · ${formatCurrency(t.importe)}`}
          />
        ) : (
          <PanelEmpty title="Ninguna tecnología" hint={VACIO} size="sm" />
        )}
      </Panel>

      <Panel className="min-w-0">
        <PanelTitle title="Importe por tecnología" />
        {isLoading ? (
          <PanelLoading height={420} />
        ) : importeBar.length > 0 ? (
          <BarrasTecnologia
            data={importeBar}
            categoria="tecnologia"
            valor="importe"
            serie="Importe"
            formato={formatCompactCurrency}
            detalle={(t) => `${formatCurrency(t.importe)} · ${formatNumber(t.count)} licitaciones`}
          />
        ) : (
          <PanelEmpty title="Ninguna tecnología" hint={VACIO} size="sm" />
        )}
      </Panel>
    </div>
  );
}
