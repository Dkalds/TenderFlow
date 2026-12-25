"use client";

/**
 * Etiquetado (active learning) — lo que enseña al producto a reconocer
 * tecnología, en tres apartados: la cola de etiquetado, el diccionario de
 * palabras y los votos sobre el asistente.
 *
 * Son apartados y no una pantalla seguida porque la cola llega a veinte
 * tarjetas: lo que fuera debajo no lo vería nadie, y lo que fuera encima la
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
import { Aviso, Segmented } from "@/components/console/panel";
import { AdminGuard } from "@/components/admin-guard";
import { useActiveLearning, type ActiveLearning } from "../_hooks/use-active-learning";
import { DiccionarioCard } from "./active-learning/diccionario-card";
import { LabelingStats } from "./active-learning/labeling-stats";
import { LabelingQueue, TechQueueChips } from "./active-learning/labeling-queue";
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
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="sr-only">Etiquetado</h1>
        <p className="text-tf-meta text-muted-foreground">
          Qué licitaciones son de TI, qué palabras las identifican y si el asistente acierta.
        </p>
        <Segmented
          aria-label="Apartado de Etiquetado"
          value={apartado}
          options={APARTADOS}
          onChange={setApartado}
        />
      </div>

      {apartado === "cola" && <Cola estado={estado} />}
      {apartado === "diccionario" && <DiccionarioCard />}
      {apartado === "asistente" && <VotosAsistenteCard />}
    </div>
  );
}

function Cola({ estado }: { estado: ActiveLearning }) {
  return (
    <>
      <Aviso tone="info" role="note">
        Por defecto la cola pone delante las licitaciones en las que reglas, LLM y modelo no coinciden
        (desacuerdo) y después las etiquetas heredadas que decían «es SAP», cada una con su motivo y la propuesta
        del LLM, que se acepta de un clic; también puedes muestrear por incertidumbre del modelo o al azar. Para
        etiquetar a mano, marca familias y fabricantes en la lista de la tarjeta, que arranca con la propuesta del
        LLM: la primera que marques es la principal. En la predicción del modelo, pulsar una tecnología la hace
        principal; con Mayús pulsada, la añade o la quita.
      </Aviso>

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

      {estado.hasTechData && <TechQueueChips techCounts={estado.techCounts} />}

      <LabelingQueue estado={estado} />
    </>
  );
}
