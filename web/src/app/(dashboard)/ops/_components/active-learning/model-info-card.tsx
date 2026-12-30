"use client";

/**
 * Ficha del clasificador: su versión, su métrica destacada y cuánto cambió
 * respecto al reentreno anterior. Sin modelo el panel lo dice en vez de pintar
 * guiones, y distingue los dos «sin modelo»: no hay ninguna versión o las hay y
 * ninguna está activa. Ninguno se arregla etiquetando: se entrena y se activa solo.
 */

import { Aviso, Fact, Panel, PanelTitle } from "@/components/console/panel";
import { cn, formatDate, formatNumber } from "@/lib/utils";
import type { HeadlineMetric, ModelVersionInfo } from "../../_lib/active-learning";

/** Nombre legible de cada métrica que puede destacar el hook. */
const NOMBRE_METRICA: Record<string, string> = {
  pr_auc: "PR-AUC",
  f1: "F1",
  accuracy: "Exactitud",
  precision: "Precisión",
  recall: "Exhaustividad",
};

const REJILLA = "grid gap-px overflow-hidden rounded-md border border-divider bg-divider";

/** Métrica de 0 a 1 con tres decimales y coma decimal (0,874). */
const tresDecimales = (valor: number) => formatNumber(valor, "es-ES", { decimales: 3 });

export function ModelInfoCard({
  activeModel,
  metric,
  metricTrend,
  feedbacksSinceTrain,
  ultimaRegistrada,
}: {
  activeModel: ModelVersionInfo | null;
  /** La versión más reciente del registro, esté activa o no; `null` si no hay ninguna. */
  ultimaRegistrada: Pick<ModelVersionInfo, "version" | "trained_at"> | null;
  metric: HeadlineMetric | null;
  metricTrend: number | null;
  feedbacksSinceTrain: number;
}) {
  return (
    <Panel>
      <PanelTitle title="Modelo de clasificación" as="h2" />
      {activeModel ? (
        <div className={cn(REJILLA, "grid-cols-2")}>
          <Fact label="Modelo activo" value={`v${activeModel.version}`} variant="codigo" />
          <Fact label="Reentrenado" value={activeModel.trained_at ? formatDate(activeModel.trained_at) : null} />
          <Fact
            label={metric ? (NOMBRE_METRICA[metric.label] ?? metric.label) : "Métrica"}
            variant="cifra"
            value={
              metric ? (
                <>
                  {tresDecimales(metric.value)}
                  {metricTrend != null && metricTrend !== 0 && (
                    <span className={cn("text-tf-meta ml-1", metricTrend > 0 ? "text-success" : "text-destructive")}>
                      {metricTrend > 0 ? "▲" : "▼"} {tresDecimales(Math.abs(metricTrend))}
                    </span>
                  )}
                </>
              ) : null
            }
          />
          <Fact label="Etiquetas desde el reentreno" value={formatNumber(feedbacksSinceTrain)} variant="cifra" />
        </div>
      ) : ultimaRegistrada ? (
        <Aviso tone="warning">
          Ninguna versión está activa. La última registrada es la{" "}
          <span className="font-mono">v{ultimaRegistrada.version}</span>
          {ultimaRegistrada.trained_at ? `, del ${formatDate(ultimaRegistrada.trained_at)}` : ""}: mientras no se active
          una, el clasificador no puntúa licitaciones nuevas.
        </Aviso>
      ) : (
        <p className="text-tf-body text-muted-foreground">
          Aún no hay un modelo registrado. El primero se entrena solo cuando haya bastantes pliegos leídos para
          examinarlo.
        </p>
      )}
    </Panel>
  );
}
