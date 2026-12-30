"use client";

/** El mapa de España por comunidades, con el conmutador licitaciones/importe. */

import dynamic from "next/dynamic";

import { Panel, PanelLoading, PanelTitle, Segmented } from "@/components/console/panel";

import type { MapMetric } from "../_hooks/use-geografia-view";

// Diferido por peso, no por necesidad: los contornos son 7 KB que solo usa esta vista.
const SpainMap = dynamic(() => import("@/components/charts/spain-map").then((m) => ({ default: m.SpainMap })), {
  loading: () => <PanelLoading height={480} />,
});

const METRICAS: { value: MapMetric; label: string }[] = [
  { value: "count", label: "Licitaciones" },
  { value: "importe", label: "Importe" },
];

export function GeografiaMapa({
  data,
  metric,
  activas,
  onMetricChange,
  onCcaaClick,
  isLoading,
}: {
  data: { ccaa: string; value: number }[];
  metric: MapMetric;
  activas: ReadonlySet<string>;
  onMetricChange: (metric: MapMetric) => void;
  onCcaaClick: (ccaa: string) => void;
  isLoading: boolean;
}) {
  return (
    <Panel className="min-w-0">
      <PanelTitle
        title={metric === "count" ? "Licitaciones por comunidad autónoma" : "Importe por comunidad autónoma"}
        actions={
          <Segmented value={metric} onChange={onMetricChange} options={METRICAS} aria-label="Métrica del mapa" />
        }
      />
      {isLoading ? (
        <PanelLoading height={480} />
      ) : (
        <SpainMap
          data={data}
          metric={metric === "count" ? "Licitaciones" : "Importe (€)"}
          activas={activas}
          onCcaaClick={onCcaaClick}
        />
      )}
    </Panel>
  );
}
