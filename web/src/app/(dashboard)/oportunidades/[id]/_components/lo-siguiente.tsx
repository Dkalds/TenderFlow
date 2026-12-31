"use client";

import * as React from "react";
import dynamic from "next/dynamic";
import { Check, ListChecks, Plus } from "lucide-react";
import { PanelError, PanelLoading, SUPERFICIE_PANEL } from "@/components/console/panel";
import { AvatarResponsable, diaYMes, Loseta } from "@/components/pursuits/pursuit-piezas";
import { cuandoToca } from "@/components/pursuits/pursuit-presenters";
import { Button } from "@/components/ui/button";
import { usePuedeEscribir } from "@/hooks/use-organization";
import { useActualizarTarea, usePursuitTasks } from "@/hooks/use-pursuit-tasks";
import { useUpdatePursuit } from "@/hooks/use-pursuits";
import { toast } from "@/lib/toast";
import { cn } from "@/lib/utils";
import type { LugarPaso } from "../../_lib/salida-fase";
import { loSiguiente, type Paso } from "../_lib/lo-siguiente";
import { useFicha } from "./ficha-contexto";

const TareasOferta = dynamic(() => import("./tareas-oferta").then((modulo) => modulo.TareasOferta), {
  loading: () => <PanelLoading height={56} />,
});

/** El verbo de cada lugar: qué pasa al pulsar junto a un paso. */
const VERBO: Record<LugarPaso, string> = {
  responsable: "Asignar",
  proxima: "Añadir",
  oferta: "Anotar",
  contraste: "Ver requisitos",
  kit: "Ver documentos",
  decision: "Ver criterios",
  campos: "Completar",
  entrega: "Ver qué falta",
};
/** Los que escriben: quien solo lee no los ve. Los demás llevan a mirar. */
const ESCRIBE: ReadonlySet<LugarPaso> = new Set(["responsable", "proxima", "oferta", "campos"]);

function Fecha({ paso }: { paso: Paso }) {
  if (!paso.vence || paso.dias == null) {
    return (
      <span
        aria-hidden="true"
        className="border-border text-muted-foreground grid size-11 flex-none place-items-center rounded-md border border-dashed"
      >
        <ListChecks className="size-4" />
      </span>
    );
  }
  const { dia, mes } = diaYMes(paso.vence);
  if (paso.dias === 0) return <Loseta arriba="Hoy" frase="Hoy" tono="hoy" />;
  return <Loseta arriba={dia} abajo={mes} frase={cuandoToca(paso.dias)} tono={paso.dias < 0 ? "pasado" : "neutro"} />;
}

function Fila({ paso, onCompletar, ocupada }: { paso: Paso; onCompletar?: () => void; ocupada: boolean }) {
  const { completar } = useFicha();
  const editable = usePuedeEscribir();
  const lugar = paso.lugar && (editable || !ESCRIBE.has(paso.lugar)) ? paso.lugar : null;
  const debajo = paso.previas.length > 0 ? `Espera a: ${paso.previas.join(", ")}` : paso.detalle;
  return (
    <li className="border-divider-subtle flex min-h-15 items-center gap-3 border-t py-2 pr-3 pl-4">
      <Fecha paso={paso} />
      <div className="min-w-0 flex-1">
        <p className="text-tf-body font-medium text-pretty wrap-anywhere">{paso.texto}</p>
        {debajo ? <p className="text-tf-meta text-muted-foreground wrap-anywhere">{debajo}</p> : null}
      </div>
      {paso.quien ? <AvatarResponsable nombre={paso.quien} /> : null}
      {onCompletar ? (
        <Button
          type="button"
          variant="outline"
          size="icon-sm"
          className="diana-tactil size-8 flex-none rounded-full md:size-8"
          aria-label={`Hecho: ${paso.texto}`}
          disabled={ocupada}
          onClick={onCompletar}
        >
          <Check aria-hidden="true" />
        </Button>
      ) : lugar ? (
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="diana-tactil text-primary flex-none font-semibold"
          aria-label={`${VERBO[lugar]}: ${paso.texto}`}
          onClick={() => completar(lugar)}
        >
          {VERBO[lugar]}
        </Button>
      ) : null}
    </li>
  );
}

/**
 * Una sola lista de lo que hay que hacer: las tareas del equipo y lo que falta
 * para salir de la fase, por orden (`_lib/lo-siguiente.ts`). Lo que es una tarea
 * se da por hecho aquí; lo demás lleva a donde se completa.
 */
export function LoSiguiente() {
  const { pursuit, salida, completar } = useFicha();
  const tareas = usePursuitTasks(pursuit.id);
  const actualizarTarea = useActualizarTarea();
  const actualizar = useUpdatePursuit(pursuit.id, { errorTitle: "No se pudo guardar la próxima acción" });
  const editable = usePuedeEscribir();
  const tituloId = React.useId();

  const hecha = ({ tarea, texto, vence }: Paso) => {
    if (tarea) {
      const cambio = { pursuitId: pursuit.id, taskId: tarea.id };
      actualizarTarea.mutate(
        { ...cambio, estado: "hecha" },
        {
          onSuccess: () =>
            toast.success("Tarea completada", {
              description: texto,
              action: {
                label: "Deshacer",
                onClick: () => actualizarTarea.mutate({ ...cambio, estado: tarea.estado }),
              },
            }),
        },
      );
      return;
    }
    actualizar.mutate(
      { next_action: null, next_action_due: null, expected_version: pursuit.version },
      {
        onSuccess: ({ version }) =>
          toast.success("Hecho", {
            description: texto,
            action: {
              label: "Deshacer",
              onClick: () =>
                actualizar.mutate({ next_action: texto, next_action_due: vence, expected_version: version }),
            },
          }),
      },
    );
  };
  const seCompleta = (paso: Paso) => editable && (paso.tarea ? paso.previas.length === 0 : paso.clave === "a-mano");

  const pasos = tareas.data ? loSiguiente({ pursuit, tareas: tareas.data, pasos: salida.salida.pasos }) : [];

  return (
    <section aria-labelledby={tituloId} className={cn(SUPERFICIE_PANEL, "min-w-0")}>
      <div className="flex min-h-14 items-center justify-between gap-3 py-2 pr-2 pl-4">
        <h2 id={tituloId} className="font-display text-tf-title font-semibold">
          Lo siguiente
        </h2>
        {editable ? (
          <Button type="button" variant="ghost" size="sm" className="diana-tactil" onClick={() => completar("proxima")}>
            <Plus aria-hidden="true" />
            Añadir tarea
          </Button>
        ) : null}
      </div>
      {tareas.isPending ? (
        <PanelLoading height={140} />
      ) : !tareas.data ? (
        <PanelError
          variant="inline"
          className="px-4 pt-0"
          title="No se pudieron cargar las tareas"
          error={tareas.error}
          onRetry={() => void tareas.refetch()}
        />
      ) : pasos.length === 0 ? (
        <p className="border-divider-subtle text-tf-body text-muted-foreground border-t px-4 py-4">
          {pursuit.status === "submitted" ? "Nada pendiente: toca esperar al órgano." : "Nada pendiente."}
        </p>
      ) : (
        <ul>
          {pasos.map((paso) => (
            <Fila
              key={paso.clave}
              paso={paso}
              ocupada={actualizarTarea.isPending || actualizar.isPending}
              onCompletar={seCompleta(paso) ? () => hecha(paso) : undefined}
            />
          ))}
        </ul>
      )}
      <div className="border-divider border-t">
        <TareasOferta />
      </div>
    </section>
  );
}
