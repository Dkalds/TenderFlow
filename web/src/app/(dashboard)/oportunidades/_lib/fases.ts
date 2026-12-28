/**
 * Las fases del tablero y la agrupación por expediente.
 *
 * Sustituye a `carriles.ts`, que agrupaba los ocho estados en cuatro carriles.
 * Agrupar escondía justo lo que el tablero tiene que enseñar: una oportunidad
 * identificada, una en cualificación y una esperando el GO/NO-GO caían en el
 * mismo sitio, así que el tablero no decía en qué punto está cada una y mover
 * una tarjeta no podía significar nada concreto.
 *
 * Ahora hay una columna por estado abierto y una sola para los tres terminales:
 * soltar en «Cerradas» no es mover, es decidir un resultado, y por eso abre el
 * diálogo de cierre en vez de parchear el estado a ciegas.
 */

import { esTerminal } from "@/hooks/use-pursuits";
import type { EstadoTerminal, Pursuit, PursuitMetrics, PursuitStatus } from "@/hooks/use-pursuits";

export type FaseKey = Exclude<PursuitStatus, EstadoTerminal> | "cerrada";

export interface Fase {
  key: FaseKey;
  titulo: string;
  /** Qué significa estar aquí, en una línea. */
  descripcion: string;
  /** Qué se dice cuando la columna está vacía, nombrando el ámbito. */
  vacio: string;
}

export const FASES: readonly Fase[] = [
  {
    key: "identified",
    titulo: "Identificada",
    descripcion: "Detectada en el Radar, sin cualificar.",
    vacio: "Nada identificado en este ámbito.",
  },
  {
    key: "qualifying",
    titulo: "En cualificación",
    descripcion: "Se está comprobando encaje y solvencia.",
    vacio: "Nada en cualificación.",
  },
  {
    key: "go_no_go",
    titulo: "Decisión",
    descripcion: "Esperando el GO o el NO-GO del comité.",
    vacio: "Ninguna decisión pendiente.",
  },
  {
    key: "preparing",
    titulo: "Preparando oferta",
    descripcion: "Trabajo activo sobre la propuesta.",
    vacio: "Ninguna oferta en preparación.",
  },
  {
    key: "submitted",
    titulo: "Presentada",
    descripcion: "Entregada, pendiente de resultado.",
    vacio: "Nada presentado.",
  },
  {
    key: "cerrada",
    titulo: "Cerradas",
    descripcion: "Ganadas, perdidas o retiradas.",
    vacio: "Nada cerrado todavía.",
  },
] as const;

/** En qué columna del tablero cae un estado. */
export function faseDe(status: PursuitStatus): FaseKey {
  return esTerminal(status) ? "cerrada" : status;
}

export interface ImporteFase {
  valor: number;
  /** Sobre la fase abierta de más importe, 0-100. */
  pct: number;
  sinImporte: number;
}

/**
 * El importe de cada fase abierta tal como lo suma el backend, y su tamaño
 * frente a la mayor. Las cerradas no entran: lo ganado se mide por lo
 * adjudicado, que va en la tira. Una fase vacía tampoco: no tiene importe, y
 * «0 €» se leería como un dato.
 */
export function importesPorFase(
  porEstado: NonNullable<PursuitMetrics["oportunidades_por_estado"]>,
): ReadonlyMap<FaseKey, ImporteFase> {
  const abiertas = porEstado.filter((fila) => !esTerminal(fila.estado) && fila.n > 0);
  const mayor = Math.max(1, ...abiertas.map((fila) => fila.importe_eur ?? 0));
  return new Map(
    abiertas.map((fila) => {
      const valor = fila.importe_eur ?? 0;
      return [faseDe(fila.estado), { valor, pct: (valor / mayor) * 100, sinImporte: fila.sin_importe ?? 0 }];
    }),
  );
}

export interface GrupoExpediente {
  licitacionId: string;
  titulo: string;
  items: Pursuit[];
}

/**
 * Las tarjetas de una fase abierta por su plazo de presentación: lo que vence
 * antes, arriba, y lo que no tiene fecha, al final. El listado llega por
 * actividad reciente, que empuja abajo justo lo que nadie ha tocado. Las
 * cerradas se quedan así: ahí lo último es lo que se busca.
 */
export function ordenarPorPlazo(items: Pursuit[]): Pursuit[] {
  const plazo = (item: Pursuit) => (item.tender_deadline ? Date.parse(item.tender_deadline) : Infinity);
  // Dos sin fecha restarían Infinity - Infinity = NaN: la comparación va aparte.
  return [...items].sort((a, b) => (plazo(a) === plazo(b) ? 0 : plazo(a) - plazo(b)));
}

/**
 * Agrupa las tarjetas de una columna por expediente, conservando el orden en
 * que llegaron: el grupo se queda en el sitio de su primera tarjeta.
 */
export function agruparPorExpediente(items: Pursuit[]): GrupoExpediente[] {
  const grupos = new Map<string, GrupoExpediente>();
  for (const item of items) {
    const grupo = grupos.get(item.licitacion_id);
    if (grupo) {
      grupo.items.push(item);
    } else {
      grupos.set(item.licitacion_id, {
        licitacionId: item.licitacion_id,
        titulo: item.tender_title ?? `Licitación ${item.licitacion_id}`,
        items: [item],
      });
    }
  }
  return [...grupos.values()];
}
