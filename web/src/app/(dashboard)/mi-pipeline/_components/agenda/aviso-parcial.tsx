/**
 * Que la agenda ha llegado recortada. Existe porque unos recuentos que describen
 * una lista recortada no son totales, y decirlo es la mitad del invariante (ADR-014).
 */

import { Aviso } from "@/components/console/aviso";
import type { PipelineAgenda } from "@/hooks/use-pursuits";

/** Qué se quedó fuera de la lista, en el orden en que la API la recorta. */
function recortes(data: PipelineAgenda): string[] {
  const partes: string[] = [];
  if (data.pursuits_truncados) partes.push("hay más oportunidades que las listadas");
  if (data.tareas_truncadas) partes.push("hay más tareas que las listadas");
  if (data.senales_truncadas) partes.push("hay más señales que las listadas");
  return partes;
}

export function AvisoParcial({ data }: { data: PipelineAgenda | undefined }) {
  const recortada = data ? recortes(data) : [];
  if (recortada.length === 0) return null;
  return (
    <Aviso tone="warning" className="flex-none">
      Agenda parcial: {recortada.join(", ")}. Los recuentos son solo de lo listado.
    </Aviso>
  );
}
