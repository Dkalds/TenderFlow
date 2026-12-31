"use client";

/**
 * Los gráficos de Tecnologías: cuánto pesa cada una y su evolución mensual,
 * cada uno con su conmutador entre licitaciones e importe.
 */

import { useState } from "react";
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
  const [metrica, setMetrica] = useState<TrendMetric>("count");
  const enEuros = metrica === "importe";
  const barras = enEuros ? importeBar : volumeBar;
  return (
    <Panel className="min-w-0">
      <PanelTitle
        title="Qué tecnologías pesan más"
        actions={
          <Segmented value={metrica} onChange={setMetrica} options={METRICAS} aria-label="Métrica de las barras" />
        }
      />
      {isLoading ? (
        <PanelLoading height={420} />
      ) : barras.length > 0 ? (
        <BarrasTecnologia
          data={barras}
          categoria="tecnologia"
          valor={metrica}
          serie={enEuros ? "Importe" : "Licitaciones"}
          formato={enEuros ? formatCompactCurrency : formatNumber}
          detalle={(t) =>
            enEuros
              ? `${formatCurrency(t.importe)} · ${formatNumber(t.count)} licitaciones`
              : `${formatNumber(t.count)} · ${formatCurrency(t.importe)}`
          }
        />
      ) : volumeBar.length > 0 ? (
        <PanelEmpty title="Sin importes" hint="Ninguna licitación con tecnología publica su importe." size="sm" />
      ) : (
        <PanelEmpty title="Ninguna tecnología" hint={VACIO} size="sm" />
      )}
    </Panel>
  );
}
