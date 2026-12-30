"use client";

/**
 * Los dos gráficos que acompañan al heatmap del Calendario: el total por mes y
 * el promedio por día de la semana.
 *
 * Los dos títulos llevan el año seleccionado porque las dos cifras dependen de
 * él: sin ese universo declarado, «media de 12 publicaciones el martes» no dice
 * de cuándo (ADR-014).
 */

import dynamic from "next/dynamic";

import { Panel, PanelEmpty, PanelLoading, PanelTitle } from "@/components/console/panel";

import type { DowPoint, MonthlyPoint } from "../_hooks/use-calendario-view";

const CalendarioMonthlyChart = dynamic(
  () =>
    import("@/components/charts/calendario-charts").then((m) => ({
      default: m.CalendarioMonthlyChart,
    })),
  { ssr: false, loading: () => <PanelLoading height={350} /> },
);
const CalendarioDowChart = dynamic(
  () =>
    import("@/components/charts/calendario-charts").then((m) => ({
      default: m.CalendarioDowChart,
    })),
  { ssr: false, loading: () => <PanelLoading height={340} /> },
);

export function CalendarioMensual({
  data,
  selectedYear,
  etiqueta = "Publicaciones",
  isLoading,
}: {
  data: MonthlyPoint[];
  selectedYear: number;
  /** «Publicaciones» o «Cierres»: nombra la serie y el título. */
  etiqueta?: string;
  isLoading: boolean;
}) {
  return (
    <Panel className="min-w-0 lg:col-span-2">
      <PanelTitle title={`${etiqueta} por mes en ${selectedYear}`} />
      {isLoading ? (
        <PanelLoading height={350} />
      ) : data.length > 0 ? (
        <CalendarioMonthlyChart data={data} etiqueta={etiqueta} />
      ) : (
        <PanelEmpty
          size="sm"
          title={`Sin ${etiqueta.toLowerCase()} en ${selectedYear}`}
          hint="Prueba con otro año o amplía el ámbito."
        />
      )}
    </Panel>
  );
}

export function CalendarioDiaSemana({
  data,
  selectedYear,
  isLoading,
}: {
  data: DowPoint[];
  selectedYear: number;
  isLoading: boolean;
}) {
  return (
    <Panel className="min-w-0">
      <PanelTitle title="Media por día de la semana" hint={String(selectedYear)} />
      {isLoading ? (
        <PanelLoading height={340} />
      ) : data.some((d) => d.promedio > 0) ? (
        <CalendarioDowChart data={data} />
      ) : (
        <PanelEmpty
          size="sm"
          title={`Sin actividad en ${selectedYear}`}
          hint="No hay días con licitaciones en este año y ámbito."
        />
      )}
    </Panel>
  );
}
