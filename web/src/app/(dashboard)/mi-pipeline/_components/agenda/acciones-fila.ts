/**
 * Las acciones de un compromiso, atadas a él: las mismas en la fila de la lista
 * y en la vista por días. Lo único que cambia de una a otra es dónde se edita
 * la próxima acción escrita a mano, y eso lo dice quien llama.
 */

import type { PipelineAgendaItem } from "@/hooks/use-pursuits";
import type { Agenda } from "../../_hooks/use-agenda";
import type { AccionesFila } from "./agenda-accion";

export function accionesDe(agenda: Agenda, item: PipelineAgendaItem, onEditarAccion: () => void): AccionesFila {
  return {
    editable: agenda.editable,
    onAbrir: () => agenda.abrir(item),
    onSeguir: () => void agenda.seguir(item),
    onDescartar: () => agenda.descartar(item),
    onCompletar: () => agenda.completarTarea(item),
    onVerCita: () => agenda.verCita(item),
    onEditarAccion,
    onVerRenovacion: agenda.verRenovacion,
    onRetirar: () => agenda.pedirRetirada([item]),
    onApuntarAccion: (accion, alGuardar) => agenda.apuntarAccion(item, accion, alGuardar),
    apuntando: agenda.apuntando,
    onDecidir: (decision, alGuardar) => agenda.decidir(item, decision, alGuardar),
    decidiendo: agenda.decidiendo,
    onFijarFechaFin: (fecha, alGuardar) => agenda.fijarFechaFin(item, fecha, alGuardar),
    guardandoFechaFin: agenda.guardandoFechaFin,
  };
}
