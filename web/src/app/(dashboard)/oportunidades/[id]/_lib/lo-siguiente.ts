/**
 * «Lo siguiente»: una sola lista con las tareas del equipo y lo que falta para
 * salir de la fase.
 *
 * Primero lo vencido y lo de hoy, luego lo que cierra la fase y luego lo que
 * tiene fecha. Lo que depende de otros (que el órgano publique un plazo o una
 * adjudicación) no entra: no hay nada que hacer.
 */
import { plazoVisual } from "@/components/pursuits/pursuit-presenters";
import { tareaAbierta, type PursuitTask } from "@/hooks/use-pursuit-tasks";
import type { Pursuit } from "@/hooks/use-pursuits";
import { GO_NO_GO } from "../../_lib/en-juego";
import type { LugarPaso, PasoSalida } from "../../_lib/salida-fase";

export interface Paso {
  clave: string;
  texto: string;
  detalle?: string;
  vence: string | null;
  /** Días que faltan; negativo si venció, `null` sin fecha. */
  dias: number | null;
  quien: string | null;
  /** La tarea de la que sale: se completa desde la fila. */
  tarea?: PursuitTask;
  /** Las que tienen que acabar antes. */
  previas: string[];
  /** Dónde se hace, si no es una tarea. */
  lugar?: LugarPaso;
}

/** Cada paso de la salida de fase, dicho como algo por hacer. */
const POR_HACER: Record<string, string> = {
  responsable: "Asignar a quien la lleva",
  proxima: "Añadir el siguiente paso",
  contraste: "Cerrar los requisitos",
  oferta: "Fijar la oferta prevista",
  kit: "Completar los documentos",
  decision: `Decidir ${GO_NO_GO}`,
  motivo: "Anotar el motivo",
  importe: "Anotar el importe adjudicado",
};

function delPaso(paso: PasoSalida): Paso[] {
  // El pliego sin leer no es un requisito pendiente, pero sí lo que toca.
  const sinLeer = paso.clave === "contraste" && paso.hecho === null && paso.detalle != null;
  if (!paso.lugar || !(paso.hecho === false || sinLeer)) return [];
  return [
    {
      clave: paso.clave,
      texto: sinLeer ? "Leer el pliego" : (POR_HACER[paso.clave] ?? paso.texto),
      detalle: paso.detalle,
      vence: null,
      dias: null,
      quien: null,
      previas: [],
      lugar: paso.lugar,
    },
  ];
}

const POR_FECHA = (a: Paso, b: Paso) => (a.dias ?? Infinity) - (b.dias ?? Infinity);

export function loSiguiente({
  pursuit,
  tareas,
  pasos,
  ahora = Date.now(),
}: {
  pursuit: Pick<Pursuit, "status" | "decision" | "next_action" | "next_action_due" | "tender_deadline">;
  tareas: readonly PursuitTask[];
  pasos: readonly PasoSalida[];
  ahora?: number;
}): Paso[] {
  const diasDe = (fecha: string | null | undefined) => plazoVisual(fecha, ahora)?.dias ?? null;
  const abiertas = tareas.filter(tareaAbierta);
  const conFecha: Paso[] = abiertas.map((tarea) => ({
    clave: `tarea-${tarea.id}`,
    texto: tarea.titulo,
    vence: tarea.vence ?? null,
    dias: diasDe(tarea.vence),
    quien: tarea.responsable_name ?? null,
    tarea,
    previas: abiertas.filter((otra) => tarea.dependencias?.includes(otra.id)).map((otra) => otra.titulo),
  }));
  // Sin tareas, lo que alguien escribió a mano; con ellas, lo deriva la API de la primera.
  if (abiertas.length === 0 && pursuit.next_action) {
    conFecha.push({
      clave: "a-mano",
      texto: pursuit.next_action,
      vence: pursuit.next_action_due ?? null,
      dias: diasDe(pursuit.next_action_due),
      quien: null,
      previas: [],
    });
  }
  if (pursuit.status === "preparing" && pursuit.tender_deadline) {
    conFecha.push({
      clave: "presentar",
      texto: "Presentar la oferta",
      vence: pursuit.tender_deadline,
      dias: diasDe(pursuit.tender_deadline),
      quien: null,
      previas: [],
      lugar: "entrega",
    });
  }
  const deFase = pasos
    // El motivo se pide al decidir: hasta entonces no es otro paso.
    .filter((paso) => !(paso.clave === "motivo" && pursuit.status === "go_no_go" && pursuit.decision === "pending"))
    .flatMap(delPaso);

  return [
    ...conFecha.filter(({ dias }) => dias != null && dias <= 0).sort(POR_FECHA),
    ...deFase,
    ...conFecha.filter(({ dias }) => dias == null || dias > 0).sort(POR_FECHA),
  ];
}
