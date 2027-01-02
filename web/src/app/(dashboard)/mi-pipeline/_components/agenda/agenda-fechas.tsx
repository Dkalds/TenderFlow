"use client";

/**
 * Las dos fechas de una oportunidad, separadas y etiquetadas por **quién manda
 * en ellas**.
 *
 * El plazo de presentación lo fija el órgano de contratación y no se negocia;
 * la próxima acción se la pone el equipo y se mueve cuando quiera. Durante meses
 * viajaron fusionadas en un solo `due_date` —el mínimo de las dos— y la fila no
 * decía cuál de las dos vencía: la gente corría por una fecha propia creyendo
 * que era la del pliego, o dejaba pasar la del pliego creyendo que era suya.
 * Ahora la API manda las dos por separado y esta caja las presenta como lo
 * que son: una externa y una interna.
 *
 * En una renovación anticipada todavía no hay pliego: la fecha externa es cuándo
 * se espera el nuevo concurso —o su plazo, si ya ha salido—, y detrás el fin del
 * contrato del que sale.
 */

import type * as React from "react";
import { cn, EMPTY, formatDate } from "@/lib/utils";
import { SectionTitle } from "@/components/console/panel";
import { EnlaceFicha } from "@/components/ficha/enlace-ficha";
import { Badge } from "@/components/ui/badge";
import type { PipelineAgendaItem } from "@/hooks/use-pursuits";
import { entreCuando, seEspera } from "@/lib/relicitacion";
import { claseChip, esAnticipada, FORMA_CHIP_PLAZO } from "./agenda-meta";
import { origenFechaFin, plazoChip } from "./agenda-texto";
import { NextActionEditor } from "./next-action-editor";

function Fecha({
  label,
  duenno,
  valor,
  detalle,
  children,
}: {
  label: string;
  duenno: "Externo" | "Interna";
  /** Ya escrito: una estimación va por meses y no como una fecha. */
  valor: string | null | undefined;
  detalle?: React.ReactNode;
  /** El chip de los días, junto a la fecha. */
  children?: React.ReactNode;
}) {
  return (
    <div className="flex items-baseline justify-between gap-2 py-0.5">
      <dt className="text-muted-foreground flex flex-none items-center gap-1.5">
        {label}
        <Badge size="sm">{duenno}</Badge>
      </dt>
      <dd className="min-w-0 text-right">
        {children} <span className="tf-tnum">{valor ?? EMPTY}</span>
        {detalle && <span className="text-tf-micro text-muted-foreground block truncate">{detalle}</span>}
      </dd>
    </div>
  );
}

export function AgendaFechas({
  item,
  editable,
  enfoque,
  soloPlazo = false,
  oportunidad,
}: {
  item: PipelineAgendaItem;
  editable: boolean;
  enfoque: number;
  /** La oportunidad ya no admite oferta: no hay próxima acción que enseñar. */
  soloPlazo?: boolean;
  /** La fila de la oportunidad de una tarea, si la agenda la trae: es la que lleva el plazo. */
  oportunidad?: PipelineAgendaItem;
}) {
  const esTarea = item.kind === "tarea";
  const accion = esTarea ? item.due_date : item.next_action_due;
  const textoAccion = esTarea ? (item.tarea_texto ?? item.next_action) : item.next_action;
  const externa = esTarea ? oportunidad : item;
  const anticipada = externa != null && esAnticipada(externa);
  const estimado = anticipada && !externa.relicitacion_licitacion_id;
  const dia = (fecha: string | null | undefined) => (fecha ? formatDate(fecha) : null);

  return (
    <div>
      <SectionTitle>Fechas</SectionTitle>
      <dl className="text-tf-meta mb-2 space-y-0.5">
        {/* En una tarea, sin la fila de su oportunidad no se sabe el plazo: la
            línea se omite, que un «—» diría que no tiene. */}
        {externa && (!esTarea || externa.due_date) && (
          <Fecha
            label={anticipada ? "Nuevo concurso" : "Presentación"}
            duenno="Externo"
            valor={estimado ? seEspera(externa) : dia(anticipada ? externa.relicitacion_limite : externa.due_date)}
            detalle={
              estimado ? (
                entreCuando(externa)
              ) : anticipada && externa.relicitacion_licitacion_id ? (
                <EnlaceFicha
                  idExterno={externa.relicitacion_licitacion_id}
                  className="text-primary font-medium underline underline-offset-4"
                >
                  Ya ha salido: ver el concurso
                </EnlaceFicha>
              ) : null
            }
          >
            {esTarea && <span className={cn(FORMA_CHIP_PLAZO, claseChip(externa))}>{plazoChip(externa)}</span>}
          </Fecha>
        )}
        {anticipada && (
          <Fecha
            label="Fin del contrato"
            duenno="Externo"
            valor={dia(externa.fecha_fin_efectiva)}
            detalle={origenFechaFin(externa.fecha_fin_origen)}
          />
        )}
        {!soloPlazo && <Fecha label="Próxima acción" duenno="Interna" valor={dia(accion)} detalle={textoAccion} />}
      </dl>
      {/* El editor a mano solo sale en la fila de una acción escrita a mano
          (`tarea_id` nulo). En las demás, la próxima acción sale de las tareas
          de abajo: dos formularios seguidos —texto, fecha y botón los dos—
          para lo mismo empujaban el panel fuera de la pantalla. */}
      {editable && esTarea && item.tarea_id == null && item.pursuit_id != null && item.version != null && (
        <NextActionEditor item={item} enfoque={enfoque} />
      )}
    </div>
  );
}
