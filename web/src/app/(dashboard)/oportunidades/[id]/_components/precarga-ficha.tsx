"use client";

import { useEtiquetas, useEtiquetasDe } from "@/hooks/use-etiquetas";
import { usePursuitChecklist } from "@/hooks/use-pursuit-checklist";
import { usePursuitGoNoGo } from "@/hooks/use-pursuit-go-no-go";
import { usePursuitKit } from "@/hooks/use-pursuit-kit";
import { usePursuitTasks } from "@/hooks/use-pursuit-tasks";

/**
 * El id de la URL como id de oportunidad, o `null` si no lo parece:
 * `/oportunidades/abc` no precarga nada (el pursuit ya dará su 404).
 */
export function idDeRuta(id: string | undefined): number | null {
  if (!id || !/^\d+$/.test(id)) return null;
  const numero = Number(id);
  return Number.isSafeInteger(numero) && numero > 0 ? numero : null;
}

/**
 * Pide, a la vez que el pursuit, lo que la vista Resumen va a necesitar y solo
 * depende del id de la URL y de la organización activa.
 *
 * Sin él sería una cascada: `/organizations` → `/pursuits/{id}` → y solo
 * entonces el contraste del pliego, el kit, las tareas, los criterios y las
 * etiquetas, porque los componentes que los piden no se montan hasta que llega
 * el pursuit. Aquí se piden con los mismos hooks —las mismas claves—, así que al
 * montarse la vista encuentran la respuesta, o la petición en vuelo, y nada se
 * pide dos veces. Cada hook sigue esperando a conocer la organización activa,
 * como el pursuit: el ámbito por organización no cambia.
 *
 * La página lo monta mientras el pursuit carga y mientras se ve «Resumen»: en
 * las otras vistas no hace falta mantener vivo lo que no enseñan.
 */
export function PrecargaFicha({ pursuitId }: { pursuitId: number }) {
  usePursuitChecklist(pursuitId);
  usePursuitKit(pursuitId);
  usePursuitTasks(pursuitId);
  usePursuitGoNoGo(pursuitId);
  useEtiquetas();
  useEtiquetasDe("oportunidad", [String(pursuitId)]);
  return null;
}
