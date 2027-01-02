/**
 * El reparto de la agenda en bloques de días, y lo que va aparte porque no es de
 * ninguno: las ofertas ya presentadas y los contratos por renovar.
 *
 * Coloca, no decide: el tramo (`banda`), los días (`dias_restantes`) y en qué
 * contador cuenta cada fila vienen de `GET /pursuits/agenda` (ADR-014). Todo
 * compromiso tiene sitio: lo que no tiene día acaba en «Sin fecha», donde se ve.
 */

import type { PipelineAgendaItem } from "@/hooks/use-pursuits";
import { type AgendaContador, bandaDe, CONTADORES, esAnticipada, esContador } from "../agenda/agenda-meta";
import { sinDecidir } from "../agenda/agenda-texto";

/** Días de la tira, hoy incluido. Más allá, la lista sigue por fechas sueltas. */
export const DIAS_TIRA = 14;

/** Qué pide la fila. De aquí salen su icono, los recuentos de la tira, el titular y los filtros. */
export type Clase = "decidir" | "presentar" | "tarea" | "plazo" | "responder" | "esperar" | "renovar";

export function claseDeFila(item: PipelineAgendaItem): Clase {
  if (item.kind === "tarea") return "tarea";
  if (item.kind === "hito") return "plazo";
  if (item.kind === "contrato" || item.kind === "renovacion" || esAnticipada(item)) return "renovar";
  const banda = bandaDe(item);
  if (banda === "en_resolucion") return "esperar";
  if (banda === "plazo_pasado") return "responder";
  return sinDecidir(item) ? "decidir" : "presentar";
}

/** Los contadores, más dos recortes que solo existen aquí: la lista no los tiene. */
export type FiltroDias = AgendaContador | "presentar" | "tareas";

export function esFiltroDias(valor: string | null): valor is FiltroDias {
  return valor === "presentar" || valor === "tareas" || esContador(valor);
}

const TAREAS: ReadonlySet<Clase> = new Set(["tarea", "plazo", "responder"]);

/** Los filtros de la vista; entre los tres cubren la lista entera. */
export const FILTROS: readonly { key: FiltroDias; label: string; vacio: string }[] = [
  { key: "go_no_go", label: "Por decidir", vacio: "No tienes nada por decidir" },
  { key: "presentar", label: "Por presentar", vacio: "No tienes ofertas por presentar" },
  { key: "tareas", label: "Tareas y plazos", vacio: "No tienes tareas ni plazos" },
];

/** El contador que ha llegado por un enlace (Resumen, un aviso) y no es uno de los filtros de siempre. */
export function contadorDeEnlace(filtro: FiltroDias | null) {
  if (FILTROS.some(({ key }) => key === filtro)) return null;
  return CONTADORES.find(({ key }) => key === filtro) ?? null;
}

export function pasa(item: PipelineAgendaItem, filtro: FiltroDias | null): boolean {
  if (filtro == null) return true;
  if (filtro === "presentar") return claseDeFila(item) === "presentar";
  if (filtro === "tareas") return TAREAS.has(claseDeFila(item));
  return (item.cuenta_en ?? []).includes(filtro);
}

/**
 * Primero el que ya tiene el nuevo concurso en plazo, y los demás por su fecha: cuándo
 * prepararlo o, con la renovación hecha, el fin. El que no tiene día que esperar, detrás.
 */
const ordenDeLoQueToca = ({ due_date: dia, relicitacion_limite: limite }: PipelineAgendaItem) =>
  `${dia && dia === limite ? 0 : 1} ${dia ?? "9999"}`;
const porLoQueToca = (a: PipelineAgendaItem, b: PipelineAgendaItem) =>
  ordenDeLoQueToca(a).localeCompare(ordenDeLoQueToca(b));

export function repartir(items: readonly PipelineAgendaItem[]) {
  const de = (clase: Clase) => items.filter((item) => claseDeFila(item) === clase);
  return {
    principal: items.filter((item) => !["esperar", "renovar"].includes(claseDeFila(item))),
    presentadas: de("esperar"),
    renovar: de("renovar").sort(porLoQueToca),
  };
}

export type Bloque =
  | { tipo: "atrasado" | "responder" | "sin_fecha"; filas: PipelineAgendaItem[] }
  | { tipo: "dia"; dia: number; filas: PipelineAgendaItem[] }
  /** Días seguidos sin nada, los dos incluidos. */
  | { tipo: "hueco"; desde: number; hasta: number };

/** A igual día, primero lo que tiene hora. El orden de la API se respeta en lo demás. */
const porHora = (a: PipelineAgendaItem, b: PipelineAgendaItem) =>
  (a.due_hora ?? "24:00").localeCompare(b.due_hora ?? "24:00");

/**
 * Los bloques, en el orden de la lista. Con un filtro puesto no se cuentan los
 * días vacíos: «Nada el jueves» sería verdad solo para el filtro.
 */
export function bloquesDe(filas: readonly PipelineAgendaItem[], { conHuecos }: { conHuecos: boolean }): Bloque[] {
  // El plazo que el pliego deja sin fecha se lee debajo de su oferta, esté donde esté.
  const conOferta = new Set(filas.filter(({ kind }) => kind === "pursuit").map(({ pursuit_id }) => pursuit_id));
  const suelto = (item: PipelineAgendaItem) => item.kind === "hito" && item.dias_restantes == null;
  const cuelga = (item: PipelineAgendaItem) => suelto(item) && conOferta.has(item.pursuit_id);
  const conLoSuyo = (lista: PipelineAgendaItem[]) =>
    lista.flatMap((item) =>
      item.kind === "pursuit"
        ? [item, ...filas.filter((otra) => suelto(otra) && otra.pursuit_id === item.pursuit_id)]
        : [item],
    );

  const atrasado: PipelineAgendaItem[] = [];
  const responder: PipelineAgendaItem[] = [];
  const sinFecha: PipelineAgendaItem[] = [];
  const porDia = new Map<number, PipelineAgendaItem[]>();
  for (const item of filas) {
    if (cuelga(item)) continue;
    const dias = item.dias_restantes;
    if (claseDeFila(item) === "responder") responder.push(item);
    else if (dias == null) sinFecha.push(item);
    else if (dias < 0 || bandaDe(item) === "vencida") atrasado.push(item);
    else porDia.set(dias, [...(porDia.get(dias) ?? []), item]);
  }

  const bloques: Bloque[] = [];
  const pon = (tipo: "atrasado" | "responder" | "sin_fecha", suyas: PipelineAgendaItem[]) => {
    if (suyas.length > 0) bloques.push({ tipo, filas: conLoSuyo(suyas) });
  };
  const ponDia = (dia: number) =>
    bloques.push({ tipo: "dia", dia, filas: conLoSuyo([...(porDia.get(dia) ?? [])].sort(porHora)) });

  pon("atrasado", atrasado);
  // Hoy sale siempre, aunque sea para decir que no hay nada.
  if (conHuecos || porDia.has(0)) ponDia(0);
  pon("responder", responder);
  for (let dia = 1; dia < DIAS_TIRA; dia += 1) {
    const ultimo = bloques.at(-1);
    if (porDia.has(dia)) ponDia(dia);
    else if (ultimo?.tipo === "hueco") ultimo.hasta = dia;
    else if (conHuecos) bloques.push({ tipo: "hueco", desde: dia, hasta: dia });
  }
  [...porDia.keys()]
    .filter((dia) => dia >= DIAS_TIRA)
    .sort((a, b) => a - b)
    .forEach(ponDia);
  pon("sin_fecha", sinFecha);
  return bloques;
}

/** Si el bloque es el de ese día, o el hueco que lo cubre. */
export function tieneElDia(bloque: Bloque, dia: number): boolean {
  if (bloque.tipo === "hueco") return bloque.desde <= dia && dia <= bloque.hasta;
  return bloque.tipo === "dia" && bloque.dia === dia;
}

export type Recuento = Record<Clase, number>;

/** Cuántas filas de cada clase hay: lo que dicen un día de la tira y el titular. */
export function contar(filas: readonly PipelineAgendaItem[]): Recuento {
  const cuenta: Recuento = { decidir: 0, presentar: 0, tarea: 0, plazo: 0, responder: 0, esperar: 0, renovar: 0 };
  for (const item of filas) cuenta[claseDeFila(item)] += 1;
  return cuenta;
}

/** Lo que cae ese día y aún se puede hacer: una tarea de ayer o un plazo de esta mañana no son de hoy. */
export function delDia(filas: readonly PipelineAgendaItem[], dia: number): PipelineAgendaItem[] {
  return filas.filter(
    (item) => item.dias_restantes === dia && claseDeFila(item) !== "responder" && bandaDe(item) !== "vencida",
  );
}
