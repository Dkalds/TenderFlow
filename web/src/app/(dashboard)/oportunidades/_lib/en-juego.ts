/**
 * Lo que dice la cabecera de «En juego»: cuántas hay, cuánto suman, cuántas
 * esperan la decisión y qué cierra antes.
 *
 * Las cuentas salen del reparto por estado de `GET /pursuits/metrics`, que es de
 * toda la organización, y nunca de las tarjetas: el listado llega recortado y
 * filtrado (ADR-014).
 */
import { esTerminal, faltaPresentar, type Pursuit, type PursuitMetrics } from "@/hooks/use-pursuits";
import { daysLeft, diaISO, formatDia, formatHoraMinuto, formatNumber, tieneHora, ZONA_ES } from "@/lib/utils";
import { FASES_ABIERTAS } from "./fases";

interface CuentaFase {
  n: number;
  importe: number;
  sinImporte: number;
}

export interface EnJuego {
  /** Las cinco fases abiertas, en su orden. */
  fases: CuentaFase[];
  abiertas: number;
  /** Importe de licitación de las abiertas, sin ponderar. */
  importe: number;
  /** Las que están en «Decisión» sin Go ni No-Go. */
  esperan: number;
  /** Las que siguen sin Go ni No-Go en cualquier fase antes de presentar, `esperan` incluidas. */
  sinDecidir: number;
  ganadas: number;
  perdidas: number;
  retiradas: number;
  /** El día de presentación más cercano, `YYYY-MM-DD`. */
  proximoCierre: string | null;
}

export function resumenEnJuego(metrics: Pick<PursuitMetrics, "oportunidades_por_estado">): EnJuego {
  const porEstado = metrics.oportunidades_por_estado ?? [];
  const cuantas = (estado: string) => porEstado.find((fila) => fila.estado === estado)?.n ?? 0;
  const abiertas = porEstado.filter((fila) => !esTerminal(fila.estado));
  // Una API anterior no trae `sin_decidir`; entonces, todas las de la fase.
  const sinDecidir = (filas: typeof porEstado) => filas.reduce((suma, fila) => suma + (fila.sin_decidir ?? fila.n), 0);
  return {
    fases: FASES_ABIERTAS.map(({ key }) => {
      const fila = porEstado.find(({ estado }) => estado === key);
      return { n: fila?.n ?? 0, importe: fila?.importe_eur ?? 0, sinImporte: fila?.sin_importe ?? 0 };
    }),
    abiertas: abiertas.reduce((suma, fila) => suma + fila.n, 0),
    importe: abiertas.reduce((suma, fila) => suma + (fila.importe_eur ?? 0), 0),
    esperan: sinDecidir(porEstado.filter(({ estado }) => estado === "go_no_go")),
    sinDecidir: sinDecidir(porEstado.filter(({ estado }) => faltaPresentar(estado))),
    ganadas: cuantas("won"),
    perdidas: cuantas("lost"),
    retiradas: cuantas("withdrawn"),
    proximoCierre:
      abiertas
        .flatMap((fila) => fila.proximo_cierre ?? [])
        .sort()
        .at(0) ?? null,
  };
}

/**
 * El valor ponderado y lo que la API deja fuera de él: lo que no tiene importe y
 * lo que se quedó sin presentar en plazo. `null` si no pudo sumar ninguna: ahí
 * un «0 €» lo afirmaría.
 */
export function ponderadoDe(
  metrics: Pick<PursuitMetrics, "pipeline_value_eur" | "pipeline_sin_importe" | "pipeline_plazo_vencido">,
): { importe: number | null; fuera: string | null } {
  const { pipeline_value_eur: importe, pipeline_sin_importe: sinImporte, pipeline_plazo_vencido: vencidas } = metrics;
  const partes = [
    // «Comparable»: puede tener importe, pero sin saber si lleva IVA.
    sinImporte ? `${formatNumber(sinImporte)} sin importe comparable` : null,
    vencidas ? `${formatNumber(vencidas)} fuera de plazo` : null,
  ].filter(Boolean);
  const fuera = partes.length ? `salvo ${partes.join(" y ")}` : null;
  return { importe: importe || !fuera ? importe : null, fuera };
}

/** «Go/No-Go» no se parte entre líneas: lleva unidores invisibles junto a la barra y el guion. */
export const GO_NO_GO = "Go/\u2060No\u2060-\u2060Go";

/** Con la fase «Decisión» vacía puede haber otras sin decidir en las anteriores: no está todo decidido. */
export function fraseDeDecision({ esperan, sinDecidir }: Pick<EnJuego, "esperan" | "sinDecidir">): string {
  if (sinDecidir === 0) return "Todo decidido.";
  if (esperan === 0) return `${formatNumber(sinDecidir)} aún sin decidir.`;
  return esperan === 1 ? `1 espera tu ${GO_NO_GO}.` : `${esperan} esperan tu ${GO_NO_GO}.`;
}

const diaDe = (iso: string) => (iso.length > 10 ? diaISO(new Date(iso)) : iso);
/** Sin hora publicada, el plazo dura todo su día. */
const instante = (iso: string) => Date.parse(tieneHora(iso) ? iso : `${iso.slice(0, 10)}T23:59:59Z`);

/**
 * Lo primero que cierra. Con la lista entera delante (`completa`) manda la
 * tarjeta, que sabe la hora: un plazo de hoy que ya pasó no se anuncia. Si no,
 * el día que da la API, y con nombre solo si la tarjeta de ese día se ve.
 *
 * Empieza diciendo de qué habla: va junto al botón «Decidir», y el órgano a
 * secas se leía como el que espera la decisión.
 */
export function fraseDePlazo(
  proximoCierre: string | null,
  items: readonly Pursuit[],
  completa: boolean,
  ahora: number = Date.now(),
): string | null {
  const primera = items
    .filter((item) => faltaPresentar(item.status) && item.tender_deadline && instante(item.tender_deadline) > ahora)
    .sort((a, b) => instante(a.tender_deadline!) - instante(b.tender_deadline!))
    .at(0);
  const suDia = primera ? diaDe(primera.tender_deadline!) : null;
  const dia = completa ? suDia : proximoCierre;
  if (!dia) return null;

  const dias = daysLeft(dia, ahora) ?? 0;
  const fecha = dias === 0 ? "hoy" : dias === 1 ? "mañana" : `el ${formatDia(dia, { day: "numeric", month: "long" })}`;
  const organo = suDia === dia ? primera?.tender_organo : null;
  if (!organo) return `Lo siguiente cierra ${fecha}.`;
  const plazo = primera!.tender_deadline!;
  const hora = dias <= 1 && tieneHora(plazo) ? ` a las ${formatHoraMinuto(plazo, "es-ES", ZONA_ES)}` : "";
  return `Lo siguiente que cierra: ${organo}, ${fecha}${hora}.`;
}
