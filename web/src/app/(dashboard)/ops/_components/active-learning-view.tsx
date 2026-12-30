"use client";

/**
 * Etiquetado (active learning) — lo que enseña al producto a reconocer
 * tecnología, en tres apartados: la cola de etiquetado, el diccionario de
 * palabras y los votos sobre el asistente.
 *
 * Son apartados y no una pantalla seguida porque la cola llega a veinte
 * expedientes: lo que fuera debajo no lo vería nadie, y lo que fuera encima la
 * empujaría fuera de la pantalla. El estado de la cola vive aquí arriba, así
 * que cambiar de apartado no pierde lo marcado.
 *
 * Vista compartida por la ruta `/active-learning` y por `?vista=etiquetado` del
 * espacio Ops. La guarda de administrador viaja con la vista (ver la nota en
 * `administracion-view.tsx`).
 *
 * El estado y las llamadas viven en `_hooks/use-active-learning.ts`; los
 * bloques de pantalla, en `_components/active-learning/`. Aquí queda el orden
 * de la página y nada más.
 */

import { useState } from "react";
import { Panel, PanelTitle, Segmented } from "@/components/console/panel";
import { AdminGuard } from "@/components/admin-guard";
import { useActiveLearning, type ActiveLearning } from "../_hooks/use-active-learning";
import { DiccionarioCard } from "./active-learning/diccionario-card";
import { LabelingStats } from "./active-learning/labeling-stats";
import { LabelingQueue } from "./active-learning/labeling-queue";
import { ModelInfoCard } from "./active-learning/model-info-card";
import { VotosAsistenteCard } from "./active-learning/votos-asistente-card";

type Apartado = "cola" | "diccionario" | "asistente";

const APARTADOS: { value: Apartado; label: string }[] = [
  { value: "cola", label: "Cola" },
  { value: "diccionario", label: "Diccionario" },
  { value: "asistente", label: "Asistente" },
];

export default function ActiveLearningView() {
  return (
    <AdminGuard>
      <ActiveLearningContent />
    </AdminGuard>
  );
}

function ActiveLearningContent() {
  const estado = useActiveLearning();
  const [apartado, setApartado] = useState<Apartado>("cola");

  return (
    <div className="space-y-6">
      <div>
        <h2 className="sr-only">Etiquetado</h2>
        <Segmented aria-label="Apartado de Etiquetado" value={apartado} options={APARTADOS} onChange={setApartado} />
      </div>

      {apartado === "cola" && <Cola estado={estado} />}
      {apartado === "diccionario" && <DiccionarioCard />}
      {apartado === "asistente" && <VotosAsistenteCard />}
    </div>
  );
}

function Cola({ estado }: { estado: ActiveLearning }) {
  return (
    // La cola primero: es el trabajo. Lo que la acompaña se consulta de vez en cuando.
    <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,1fr)_20rem]">
      <div className="min-w-0 space-y-4">
        <LabelingQueue estado={estado} />
      </div>
      <aside aria-label="Contexto de la cola" className="grid min-w-0 items-start gap-4 md:grid-cols-2 xl:grid-cols-1">
        <LabelingStats
          stats={estado.stats}
          statsLoading={estado.statsLoading}
          queueSize={estado.queueSize}
          queueLoading={estado.queueLoading}
        />
        <ModelInfoCard
          activeModel={estado.activeModel}
          metric={estado.metric}
          metricTrend={estado.metricTrend}
          feedbacksSinceTrain={estado.feedbacksSinceTrain}
          ultimaRegistrada={estado.ultimaRegistrada}
        />
        {estado.hasTechData && (
          <Panel>
            <PanelTitle title="Tecnologías en cola" as="h2" />
            <dl className="text-tf-body space-y-1">
              {Object.entries(estado.techCounts)
                .sort(([, a], [, b]) => b - a)
                .map(([tech, n]) => (
                  <div key={tech} className="flex justify-between gap-3">
                    <dt className="text-muted-foreground min-w-0 truncate">{tech}</dt>
                    <dd className="tf-tnum font-medium">{n}</dd>
                  </div>
                ))}
            </dl>
          </Panel>
        )}
      </aside>
    </div>
  );
}
