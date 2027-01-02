import type { PipelineAgendaItem } from "@/hooks/use-pursuits";
import { esRevisionDeContrato } from "./agenda-meta";

/**
 * Los atajos, con lo que tiene que haber delante para que hagan algo. La barra
 * anunciaba los cinco siempre: en Compromisos, sin tareas ni señales, tres de
 * ellos eran teclas muertas.
 */
const SHORTCUTS: { key: string; label: string; aplica?: (item: PipelineAgendaItem) => boolean }[] = [
  { key: "J K", label: "navegar" },
  { key: "S", label: "abrir oportunidad", aplica: (item) => item.kind === "senal" || item.kind === "renovacion" },
  { key: "X", label: "descartar", aplica: (item) => item.kind === "senal" },
  {
    key: "C",
    label: "completar tarea",
    aplica: (item) => item.kind === "tarea" && !esRevisionDeContrato(item),
  },
  { key: "⏎", label: "abrir" },
];

/** Los atajos que hacen algo con las filas que se están viendo; los que escriben, solo si `editable`. */
export function atajosPara(items: readonly PipelineAgendaItem[], editable: boolean): { key: string; label: string }[] {
  return SHORTCUTS.filter((atajo) => !atajo.aplica || (editable && items.some(atajo.aplica)));
}
