/**
 * Lo que dice «Resultados»: dónde ha acabado cada oportunidad del periodo, y la
 * frase que lo resume.
 *
 * Todo sale de `GET /pursuits/metrics` sobre el periodo pedido. El reparto por
 * estado es exacto —cada oportunidad está en uno— y por eso los brazos del río
 * suman lo identificado.
 */
import type { PursuitMetrics } from "@/hooks/use-pursuits";
import { perdidasAnteOtro } from "@/lib/motivos-perdida";
import { formatNumber } from "@/lib/utils";
import { resumenEnJuego } from "./en-juego";

export interface Embudo {
  identificadas: number;
  /** Todas las que llegaron a oferta, también las que se retiraron después. */
  presentadas: number;
  /** Abiertas y sin presentar. */
  enJuego: number;
  retiradas: number;
  esperan: number;
  ganadas: number;
  /** Las que ganó otro. */
  perdidas: number;
  /** Las que no ganó nadie: desiertas o anuladas. */
  desiertas: number;
}

export function embudoDe(metrics: PursuitMetrics): Embudo {
  const { fases, abiertas, retiradas } = resumenEnJuego(metrics);
  const esperan = fases.at(-1)!.n;
  return {
    identificadas: metrics.pursuits_identified,
    presentadas: metrics.pursuits_submitted,
    enJuego: abiertas - esperan,
    retiradas,
    esperan,
    ganadas: metrics.pursuits_won,
    perdidas: perdidasAnteOtro(metrics),
    desiertas: metrics.pursuits_desiertas,
  };
}

export type RepartoPerdidas =
  | { estado: "publicable"; filas: NonNullable<PursuitMetrics["perdidas_por_motivo"]> }
  | { estado: "insuficiente"; perdidas: number; minimo: number };

/**
 * El reparto tal como se puede pintar. El mínimo lo aplica el backend —por
 * debajo devuelve la lista vacía—; aquí sólo se distingue «vacío porque no
 * llega» de «hay reparto», para decir cuántas faltan en vez de un hueco mudo.
 */
export function repartoPerdidas(metrics: PursuitMetrics): RepartoPerdidas {
  return reparto(metrics.perdidas_por_motivo, perdidasAnteOtro(metrics), metrics.perdidas_n_minimo);
}

/** Lo mismo para las retiradas, con el mismo mínimo. */
export function repartoRetiradas(metrics: PursuitMetrics): RepartoPerdidas {
  const retiradas = metrics.oportunidades_por_estado?.find((estado) => estado.estado === "withdrawn")?.n ?? 0;
  return reparto(metrics.retiradas_por_motivo, retiradas, metrics.perdidas_n_minimo);
}

function reparto(filas: PursuitMetrics["perdidas_por_motivo"] = [], perdidas: number, minimo: number): RepartoPerdidas {
  return filas.length > 0 ? { estado: "publicable", filas } : { estado: "insuficiente", perdidas, minimo };
}

/** Los motivos que se pueden decir en la frase; «otro» y los cierres sin motivo no explican nada. */
const POR: Record<string, string> = {
  precio: "por precio",
  tecnica: "por la oferta técnica",
  solvencia: "por solvencia",
  plazo: "por plazo",
};

/** El motivo que manda, o `null` si no hay muestra o hay empate. */
function porQuePierdes(metrics: PursuitMetrics): string | null {
  const reparto = repartoPerdidas(metrics);
  if (reparto.estado === "insuficiente") return null;
  const [primero, segundo] = reparto.filas;
  if (!POR[primero.motivo] || primero.n === segundo?.n) return null;
  return primero.pct >= 0.5 ? `Pierdes ${POR[primero.motivo]}.` : `Pierdes sobre todo ${POR[primero.motivo]}.`;
}

function cuantasGanas(ganadas: number, resueltas: number): string {
  if (resueltas === 0) return "Nada resuelto todavía.";
  if (ganadas === 0)
    return resueltas === 1 ? "Una resuelta, y perdida." : `Ninguna ganada de ${formatNumber(resueltas)}.`;
  if (ganadas === resueltas) {
    return resueltas === 1 ? "Una resuelta, y ganada." : `Has ganado las ${formatNumber(resueltas)} resueltas.`;
  }
  // La cuenta y no una tasa: con dos resueltas, «una de cada dos» promete lo que no se sabe.
  return `Has ganado ${formatNumber(ganadas)} de ${formatNumber(resueltas)}.`;
}

/** La frase de la banda. Las desiertas no cuentan: no las ganó nadie, tampoco otro. */
export function cabeceraResultados(metrics: PursuitMetrics): {
  primera: string;
  segunda: string | null;
  espera: boolean;
} {
  const { identificadas, ganadas, perdidas, esperan } = embudoDe(metrics);
  if (identificadas === 0) return { primera: "Nada en este periodo.", segunda: null, espera: false };
  const motivo = porQuePierdes(metrics);
  const pendientes = esperan ? `${formatNumber(esperan)} ${esperan === 1 ? "espera" : "esperan"} resultado.` : null;
  return {
    primera: cuantasGanas(ganadas, ganadas + perdidas),
    segunda: motivo ?? pendientes,
    espera: motivo !== null,
  };
}

/** Lo que se tarda en decidir, en la unidad que se lee mejor. */
export function duracion(horas: number | null | undefined): string | null {
  if (horas == null) return null;
  if (horas >= 48) return `${formatNumber(Math.round(horas / 24))} días`;
  return `${formatNumber(Math.round(horas))} h`;
}
