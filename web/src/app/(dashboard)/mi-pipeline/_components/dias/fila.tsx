"use client";

/**
 * Una fila de la agenda por días: qué hacer, de quién es, cuánto y hasta cuándo, y
 * un botón. La acción es la que ya decide `agenda-accion.tsx`; aquí solo cambia
 * que la tarea se completa desde su casilla.
 */

import Link from "next/link";
import { CircleHelp, Send } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import type { PipelineAgendaItem } from "@/hooks/use-pursuits";
import { filaQueSeCierra } from "@/lib/movimiento";
import { cn, formatCompactCurrency } from "@/lib/utils";
import type { Agenda } from "../../_hooks/use-agenda";
import { accionesDe } from "../agenda/acciones-fila";
import { AgendaAccion } from "../agenda/agenda-accion";
import { destinoDe, esRevisionDeContrato, ICONOS } from "../agenda/agenda-meta";
import { importeDe } from "../agenda/agenda-texto";
import { type Clase, claseDeFila } from "./reparto";
import { contextoDeFila, momentoDeFila, tituloDeFila } from "./texto";

const CASILLA = "flex size-7 flex-none items-center justify-center rounded-md";

const MARCAS: Partial<Record<Clase, { Icono: typeof Send; color: string }>> = {
  presentar: { Icono: Send, color: "bg-primary-selected text-primary" },
  decidir: { Icono: CircleHelp, color: "bg-sol text-sol-foreground" },
  plazo: { Icono: ICONOS.hito, color: "bg-secondary text-foreground" },
  responder: { Icono: CircleHelp, color: "bg-secondary text-foreground" },
  tarea: { Icono: ICONOS.tarea, color: "bg-secondary text-foreground" },
};

/** El botón de la fila. El editor de la acción escrita a mano está en la oportunidad: «Editar acción» lleva a ella. */
export function AccionDeFila({ item, agenda }: { item: PipelineAgendaItem; agenda: Agenda }) {
  return (
    <AgendaAccion
      item={item}
      filtro={agenda.filtro}
      enFicha="outline"
      acciones={accionesDe(agenda, item, () => agenda.leer(item))}
    />
  );
}

export function Fila({
  item,
  oferta,
  conResponsable,
  agenda,
  ahora,
}: {
  item: PipelineAgendaItem;
  conResponsable: boolean;
  /** La oferta de la que cuelga una tarea o un plazo, si está en la agenda. */
  oferta?: PipelineAgendaItem;
  agenda: Agenda;
  ahora: Date;
}) {
  const clase = claseDeFila(item);
  const titulo = tituloDeFila(item);
  const importe = ["presentar", "decidir", "responder"].includes(clase) ? importeDe(item) : null;
  const momento = momentoDeFila(item);
  // La acción escrita a mano no tiene tarea que cerrar, y la obligación de un contrato se revisa.
  const completable = agenda.editable && clase === "tarea" && item.tarea_id != null && !esRevisionDeContrato(item);
  const marca = MARCAS[clase];

  return (
    <li
      data-fila
      ref={filaQueSeCierra}
      aria-label={titulo}
      className="border-divider-subtle grid grid-cols-[1.75rem_minmax(0,1fr)] items-start gap-x-3 gap-y-2 border-t px-4 py-3 first:border-t-0 @3xl:grid-cols-[1.75rem_minmax(0,1fr)_auto] @3xl:items-center @3xl:pr-5 @3xl:pl-0"
    >
      {completable ? (
        <span className={CASILLA}>
          <Checkbox
            checked={agenda.completando === item.tarea_id}
            aria-label={`Completar: ${titulo}`}
            onCheckedChange={() => agenda.completando == null && agenda.completarTarea(item)}
            className="diana-tactil hover:border-primary hover:bg-primary-selected flex size-5 items-center justify-center rounded-sm border-2"
          />
        </span>
      ) : (
        marca && (
          <span className={cn(CASILLA, marca.color)}>
            <marca.Icono aria-hidden="true" className="h-4 w-4" />
          </span>
        )
      )}
      <div className="min-w-0">
        <p className={cn("text-tf-body text-pretty", completable ? "font-medium" : "font-semibold")}>
          <Link href={destinoDe(item)} className="hover:text-primary rounded-sm hover:underline">
            {titulo}
          </Link>
        </p>
        <p className="text-tf-meta text-muted-foreground line-clamp-2 text-pretty">
          {contextoDeFila(item, { oferta, conResponsable, ahora })}
        </p>
      </div>
      <div className="col-start-2 flex flex-wrap items-center justify-between gap-x-4 gap-y-2 empty:hidden @3xl:col-start-3 @3xl:justify-end">
        {(importe != null || momento) && (
          <p className="tf-tnum text-tf-meta whitespace-nowrap @3xl:text-right">
            {importe != null && (
              <span className="text-tf-body font-semibold @3xl:block">{formatCompactCurrency(importe)}</span>
            )}{" "}
            {momento && (
              <span
                className={(item.dias_restantes ?? 0) < 0 ? "text-destructive font-medium" : "text-muted-foreground"}
              >
                {momento}
              </span>
            )}
          </p>
        )}
        {!completable && (
          <span className="ml-auto flex flex-none flex-wrap gap-2 @3xl:min-w-33 @3xl:justify-end">
            {agenda.editable && clase === "responder" && (
              // Registrarla pide la fecha y el precio, y eso está en su ficha.
              <Button asChild variant="outline" size="sm">
                <Link href={destinoDe(item)}>Sí, presentada</Link>
              </Button>
            )}
            <AccionDeFila item={item} agenda={agenda} />
          </span>
        )}
      </div>
    </li>
  );
}
