"use client";

/**
 * La cola en sí: progreso de la sesión, selector de estrategia y los
 * expedientes pendientes con sus cuatro estados (error, carga, vacía, lista).
 *
 * Una hoja con un solo expediente abierto y los demás en una línea: con los
 * veinte desplegados no se veía ni qué quedaba ni por dónde se iba. Al decidir
 * uno se abre el siguiente, y el foco va con él; pulsar otra línea la abre.
 *
 * Recibe el estado completo del hook y no el desglose en veinte props: cada
 * ficha necesita su rebanada de la selección por expediente, y trocearlo aquí
 * solo desplazaría el mismo acoplamiento a la firma.
 */

import { useEffect, useRef, useState } from "react";
import { PanelEmpty, PanelError, Segmented, SUPERFICIE_PANEL } from "@/components/console/panel";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";
import type { ActiveLearning } from "../../_hooks/use-active-learning";
import { motivoLegible, type Strategy } from "../../_lib/active-learning";
import { QueueItemCard } from "./queue-item-card";

const ESTRATEGIAS: { value: Strategy; label: string }[] = [
  { value: "desacuerdo", label: "Desacuerdo" },
  { value: "uncertainty", label: "Incertidumbre" },
  { value: "random", label: "Aleatoria" },
];

export function LabelingQueue({ estado }: { estado: ActiveLearning }) {
  const { items, pendingItems, queueLoading, queueError, dismissedCount, strategy } = estado;
  const [elegido, setElegido] = useState<string | null>(null);

  // El elegido o, si ya se decidió, el siguiente pendiente en el orden de la cola.
  const desde = items.findIndex((it) => it.id_externo === elegido);
  const pendientes = new Set(pendingItems.map((it) => it.id_externo));
  const abierto =
    items.find((it, i) => i >= desde && pendientes.has(it.id_externo))?.id_externo ?? pendingItems[0]?.id_externo;

  // El botón pulsado se desmonta al pasar de ficha: sin esto el foco se pierde en
  // `body`. Si está en otro control (la estrategia), no se le quita.
  const ficha = useRef<HTMLDivElement>(null);
  const anterior = useRef(abierto);
  useEffect(() => {
    if (anterior.current !== abierto && anterior.current && document.activeElement === document.body) {
      ficha.current?.focus();
    }
    anterior.current = abierto;
  }, [abierto]);

  return (
    <>
      <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
        <div className="min-w-0 flex-1 basis-72">
          <h2 className="font-display text-tf-title font-semibold">Cola de etiquetado</h2>
          {items.length > 0 && (
            <div className="mt-1 flex items-center gap-3">
              <p className="tf-tnum text-tf-body text-muted-foreground">
                {dismissedCount} de {items.length} revisadas en esta sesión
              </p>
              <div className="bg-muted h-2 max-w-xs flex-1 overflow-hidden rounded-full">
                {/* Sin transición, como las demás barras (docs/frontend-motion.md):
                    animar `width` fuerza layout en cada frame, y el avance se lee
                    mejor si salta al valor nuevo al descartar. */}
                <div
                  className="bg-primary h-full rounded-full"
                  style={{
                    width: `${Math.min((dismissedCount / items.length) * 100, 100)}%`,
                  }}
                />
              </div>
            </div>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-tf-meta text-muted-foreground">Estrategia</span>
          <Segmented
            aria-label="Estrategia de muestreo"
            value={strategy}
            options={ESTRATEGIAS}
            onChange={estado.setStrategy}
          />
        </div>
      </div>

      <div className="text-tf-meta text-muted-foreground max-w-prose space-y-1">
        {/* D55: las estrategias por desacuerdo e incertidumbre llevaban la
            probabilidad del clasificador SAP; sin versión validada no se enseña. */}
        {strategy !== "random" && estado.senalClasificador?.validada === false && (
          <p>
            La confianza del clasificador SAP no se muestra: ninguna versión activa ha pasado la evaluación, así que su
            probabilidad no es una señal.
          </p>
        )}
        <details>
          <summary className="hover:text-foreground min-h-6 cursor-pointer content-center select-none max-md:min-h-8">
            Cómo se etiqueta
          </summary>
          <ul className="mt-1 list-disc space-y-1 pl-4 leading-relaxed">
            <li>
              «Desacuerdo» pone delante las licitaciones en las que reglas, LLM y modelo no coinciden y después las
              etiquetas heredadas que decían «es SAP». «Incertidumbre» trae las que hacen dudar al modelo.
            </li>
            <li>La propuesta del LLM se acepta de un clic.</li>
            <li>A mano, marca familias y fabricantes en la lista: la primera que marques es la principal.</li>
            <li>
              En la predicción del modelo, pulsar una tecnología la hace principal; con Mayús pulsada, la añade o la
              quita.
            </li>
          </ul>
        </details>
      </div>

      {queueError != null && (
        <PanelError title="No se pudo cargar la cola de etiquetado" error={queueError} onRetry={estado.retryQueue} />
      )}

      {queueLoading && (
        <div className="space-y-3">
          <Skeleton className="h-80 w-full rounded-xl" />
          <Skeleton className="h-40 w-full rounded-xl" />
        </div>
      )}

      {!queueLoading && queueError == null && pendingItems.length === 0 && (
        <PanelEmpty
          title={items.length === 0 ? "No hay licitaciones en la cola" : "Has revisado toda la cola de esta sesión"}
          hint={
            items.length === 0
              ? "Cuando reglas, LLM y modelo no coincidan en alguna licitación, o el modelo dude de ella, aparecerá aquí para que la etiquetes."
              : "Cambia de estrategia o vuelve más tarde para ver más."
          }
        />
      )}

      {!queueLoading && pendingItems.length > 0 && (
        <ol
          aria-label="Licitaciones por etiquetar"
          className={cn(SUPERFICIE_PANEL, "divide-divider divide-y overflow-hidden")}
        >
          {pendingItems.map((item) => {
            const id = item.id_externo;
            const titulo = item.titulo ?? "Sin título";
            return (
              <li key={id}>
                {id === abierto ? (
                  <div
                    ref={ficha}
                    tabIndex={-1}
                    role="group"
                    aria-label={`Etiquetar: ${titulo}`}
                    className="-outline-offset-2"
                  >
                    <QueueItemCard
                      item={item}
                      activeModel={estado.activeModel}
                      taxonomia={estado.taxonomia}
                      seleccion={estado.seleccionDe(id)}
                      note={estado.notes[id] ?? ""}
                      noteExpanded={estado.expandedNotes.has(id)}
                      descExpanded={estado.expandedDesc.has(id)}
                      isSubmitting={estado.isSubmitting}
                      onSelectTech={(tech, shiftKey) => estado.selectTech(id, tech, shiftKey)}
                      onToggleTech={(codigo) => estado.toggleTech(id, codigo)}
                      onClearSelection={() => estado.clearSelection(id)}
                      onToggleNote={() => estado.toggleNote(id)}
                      onToggleDesc={() => estado.toggleDesc(id)}
                      onNoteChange={(value) => estado.setNote(id, value)}
                      onConfirm={() => estado.confirmLabel(id)}
                      onNotRelevant={() => estado.markNotRelevant(id)}
                      onAcceptLlm={() => estado.acceptLlmProposal(id)}
                      onTiWithoutFamily={() => estado.markTiWithoutFamily(id)}
                      onSkip={() => estado.skip(id)}
                    />
                  </div>
                ) : (
                  <button
                    type="button"
                    aria-expanded={false}
                    onClick={() => setElegido(id)}
                    className="hover:bg-primary-hover block w-full px-4 py-2.5 text-left -outline-offset-2 transition-colors md:px-6"
                  >
                    <span className="text-tf-body block truncate font-medium">{titulo}</span>
                    <span className="text-tf-meta text-muted-foreground block truncate">
                      {[item.organo, item.motivo && motivoLegible(item.motivo)].filter(Boolean).join(" · ")}
                    </span>
                  </button>
                )}
              </li>
            );
          })}
        </ol>
      )}
    </>
  );
}
