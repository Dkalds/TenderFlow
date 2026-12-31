/**
 * El reparto de la agenda en tiras de días y en la cinta de contratos.
 *
 * Coloca, no decide: el tramo (`banda`), los días (`dias_restantes`) y el orden
 * vienen de `GET /pursuits/agenda` (ADR-014), y lo que cae el mismo día conserva
 * el suyo. Todo compromiso tiene sitio: el que no encaja en ninguna regla acaba
 * en «Sin fecha», donde se ve, y no en ninguna parte.
 */

import type { PipelineAgendaItem } from "@/hooks/use-pursuits";
import { type AgendaContador, bandaDe, esAnticipada } from "../agenda/agenda-meta";

/** Días que tienen tira propia. */
export const DIAS_CON_TIRA = 15;
/** Hasta dónde llega la tira que los sigue; más allá, «Más adelante». */
export const DIAS_QUINCENA = 30;

export type ClaveTira = "atrasado" | "hoy" | `dia-${number}` | "quincena" | "despues" | "sin_fecha";

/** Una fila de la agenda con lo que cuelga de ella: las tareas y los plazos de esa oferta. */
export interface Compromiso {
  item: PipelineAgendaItem;
  cuelgan: PipelineAgendaItem[];
}

export interface Tira {
  clave: ClaveTira;
  /** Días que faltan: 0 en Hoy, 1–15 en la suya y `null` en las que no son un día. */
  dia: number | null;
  compromisos: Compromiso[];
  /** «Por cerrar» en Atrasado y «Presentadas, a la espera» en Sin fecha; vacío en el resto. */
  segundo: Compromiso[];
}

export interface Abanico {
  tiras: Tira[];
  cinta: Compromiso[];
}

function sitioDe(item: PipelineAgendaItem): ClaveTira | "cinta" {
  const banda = bandaDe(item);
  const dias = item.dias_restantes;
  if (banda === "plazo_pasado") return "atrasado";
  if (banda === "en_resolucion" || dias == null) return "sin_fecha";
  // Antes que «vencida»: una ventana de relicitación abierta hace dos meses
  // sigue a tiempo hasta que acaba el contrato.
  if ((item.kind === "contrato" || esAnticipada(item)) && dias <= DIAS_QUINCENA) return "cinta";
  if (banda === "vencida" || dias < 0) return "atrasado";
  if (dias === 0) return "hoy";
  if (dias <= DIAS_CON_TIRA) return `dia-${dias}`;
  return dias <= DIAS_QUINCENA ? "quincena" : "despues";
}

const porDias = (a: Compromiso, b: Compromiso) => (a.item.dias_restantes ?? 0) - (b.item.dias_restantes ?? 0);

/** «9999» detrás de cualquier fecha: el contrato cuyo final no se sabe va el último. */
const porFin = (a: Compromiso, b: Compromiso) =>
  (a.item.fecha_fin_efectiva ?? "9999").localeCompare(b.item.fecha_fin_efectiva ?? "9999");

export function repartir(items: readonly PipelineAgendaItem[]): Abanico {
  const tira = (clave: ClaveTira, dia: number | null = null): Tira => ({ clave, dia, compromisos: [], segundo: [] });
  const tiras = [
    tira("atrasado"),
    tira("hoy", 0),
    ...Array.from({ length: DIAS_CON_TIRA }, (_, indice) => tira(`dia-${indice + 1}`, indice + 1)),
    tira("quincena"),
    tira("despues"),
    tira("sin_fecha"),
  ];
  const porClave = new Map(tiras.map((una) => [una.clave, una]));
  const cinta: Compromiso[] = [];

  // Las oportunidades primero: una tarea de hoy llega antes que su oferta del jueves.
  const ofertas = new Map<number, Compromiso>();
  for (const item of items) {
    if (item.kind === "pursuit" && item.pursuit_id != null) ofertas.set(item.pursuit_id, { item, cuelgan: [] });
  }

  for (const item of items) {
    const oferta = item.pursuit_id == null ? undefined : ofertas.get(item.pursuit_id);
    if (oferta && cuelgaDe(item, oferta.item)) {
      oferta.cuelgan.push(item);
      continue;
    }
    const compromiso = oferta?.item === item ? oferta : { item, cuelgan: [] };
    const sitio = sitioDe(item);
    const destino = porClave.get(sitio as ClaveTira);
    if (!destino) cinta.push(compromiso);
    else if (["plazo_pasado", "en_resolucion"].includes(bandaDe(item))) destino.segundo.push(compromiso);
    else destino.compromisos.push(compromiso);
  }

  // La API ordena por grupo (la oferta con sus tareas). Al separar un grupo por
  // días, ese orden deja de ser el de las fechas en las tiras que juntan varios.
  porClave.get("quincena")!.compromisos.sort(porDias);
  porClave.get("despues")!.compromisos.sort(porDias);
  cinta.sort(porFin);

  return { tiras: tiras.filter((una) => una.dia != null || una.clave === "quincena" || ocupada(una)), cinta };
}

/**
 * Si la fila se pinta dentro de la ficha de su oferta: cae en su misma tira, el
 * mismo día. El plazo que el pliego deja sin fecha va con ella esté donde esté;
 * en «Sin fecha» parecería trabajo sin planificar.
 */
function cuelgaDe(item: PipelineAgendaItem, oferta: PipelineAgendaItem): boolean {
  if (item.kind === "hito" && item.dias_restantes == null) return true;
  return (
    (item.kind === "hito" || item.kind === "tarea") &&
    item.dias_restantes === oferta.dias_restantes &&
    bandaDe(item) === bandaDe(oferta) &&
    sitioDe(item) === sitioDe(oferta)
  );
}

export function deLaTira(tira: Tira): Compromiso[] {
  return [...tira.compromisos, ...tira.segundo];
}

export function ocupada(tira: Tira): boolean {
  return tira.compromisos.length > 0 || tira.segundo.length > 0;
}

/** Cuántas cosas son, contando lo que cuelga de cada una; con un contador, cuántas de ellas cuentan. */
export function cuantos(compromisos: readonly Compromiso[], filtro: AgendaContador | null = null): number {
  const todas = compromisos.flatMap(({ item, cuelgan }) => [item, ...cuelgan]);
  return filtro ? todas.filter(({ cuenta_en }) => cuenta_en?.includes(filtro)).length : todas.length;
}

/** Si el compromiso, o algo que cuelga de él, está en ese contador. Lo dice la API (`cuenta_en`). */
export function cuentaEn(compromiso: Compromiso, filtro: AgendaContador): boolean {
  return cuantos([compromiso], filtro) > 0;
}

/**
 * La tira con la que se entra: el primer día con algo de hoy en adelante; si no
 * hay, lo atrasado; si tampoco, Hoy. Con un contador puesto, la primera que
 * tenga algo suyo.
 */
export function tiraDeEntrada({ tiras }: Abanico, filtro: AgendaContador | null): ClaveTira {
  const conFiltro = filtro && tiras.find((tira) => deLaTira(tira).some((compromiso) => cuentaEn(compromiso, filtro)));
  if (conFiltro) return conFiltro.clave;
  const ocupadas = tiras.filter((tira) => ocupada(tira) && tira.clave !== "sin_fecha");
  const primera = ocupadas.find(({ clave }) => clave !== "atrasado") ?? ocupadas[0];
  return primera?.clave ?? "hoy";
}
