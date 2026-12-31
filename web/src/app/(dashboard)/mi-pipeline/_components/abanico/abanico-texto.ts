/**
 * Lo que dicen las tiras y las fichas del abanico. Solo redacta: el tramo, los
 * días y lo que cuenta en cada contador vienen de la API (ADR-014), y las frases
 * que ya escribía la lista se toman de `agenda-texto.ts`.
 */

import { cuandoToca } from "@/components/pursuits/pursuit-presenters";
import type { PipelineAgendaItem } from "@/hooks/use-pursuits";
import { separarFormula } from "@/lib/formula-titulo";
import { diaISO, diaISOEnDias, formatPartesDia as escribir, truncate } from "@/lib/utils";
import {
  type AgendaContador,
  bandaDe,
  CONTADORES,
  esAnticipada,
  esRevisionDeContrato,
  etiquetaKind,
} from "../agenda/agenda-meta";
import {
  cierreDelExpediente,
  fechaDeFila,
  origenDelHito,
  origenFechaFin,
  sinDecidir,
  tituloDe,
} from "../agenda/agenda-texto";
import { cuantos, deLaTira, DIAS_CON_TIRA, DIAS_QUINCENA, type Tira } from "./abanico-tiras";

export type Marca = "oferta" | "sin_decidir" | "tarea" | "presentada" | "renovar";

export const NOMBRE_MARCA: Record<Marca, string> = {
  oferta: "Oferta",
  sin_decidir: "Sin decidir",
  tarea: "Tarea o plazo",
  presentada: "Presentada",
  renovar: "Contrato por renovar",
};

export function marcaDe(item: PipelineAgendaItem): Marca {
  if (item.kind === "contrato" || item.kind === "renovacion" || esAnticipada(item)) return "renovar";
  if (item.kind === "tarea" || item.kind === "hito") return "tarea";
  if (bandaDe(item) === "en_resolucion") return "presentada";
  return sinDecidir(item) ? "sin_decidir" : "oferta";
}

function objetoDe(item: PipelineAgendaItem): string {
  return separarFormula(item.titulo ?? item.licitacion_id).resto;
}

/** Cómo se reconoce de un vistazo: una oferta por su órgano; una tarea, por lo que hay que hacer. */
export function rotuloDe(item: PipelineAgendaItem): string {
  return item.kind === "tarea" || item.kind === "hito" ? tituloDe(item) : (item.organo ?? objetoDe(item));
}

/** Medianoche local y no UTC: `new Date("2027-01-05")` es el día 4 al oeste de Greenwich. */
const diaLocal = (iso: string) => new Date(`${iso.slice(0, 10)}T00:00:00`);

const conMayuscula = (texto: string) => texto.charAt(0).toUpperCase() + texto.slice(1);

/** El día de Madrid, que es el reloj de `dias_restantes`. */
const dentroDe = (dias: number, ahora: Date) => diaLocal(diaISOEnDias(dias, ahora));

export interface NombreTira {
  corto: string;
  /** El día del mes; `null` en las tiras que no son un día. */
  numero: number | null;
  /** Lo que va junto al número gigante: día de la semana, mes y cuánto falta. */
  junto: string[];
  largo: string;
}

export function nombreDeTira({ clave, dia }: Tira, ahora: Date): NombreTira {
  if (dia != null) {
    const fecha = dentroDe(dia, ahora);
    const semana = escribir(fecha, { weekday: "long" });
    const mes = escribir(fecha, { month: "long" });
    const entero = `${semana} ${fecha.getDate()} de ${mes}`;
    return {
      corto: dia === 0 ? "hoy" : escribir(fecha, { weekday: "short" }),
      numero: fecha.getDate(),
      junto: [semana, mes, conMayuscula(cuandoToca(dia))],
      largo: dia === 0 ? `Hoy, ${entero}` : conMayuscula(entero),
    };
  }
  const suelto = (corto: string, largo = conMayuscula(corto)) => ({ corto, numero: null, junto: [], largo });
  if (clave === "despues") return suelto("más adelante");
  if (clave === "sin_fecha") return suelto("sin fecha");
  if (clave !== "quincena") return suelto("atrasado");

  const desde = dentroDe(DIAS_CON_TIRA + 1, ahora);
  const hasta = dentroDe(DIAS_QUINCENA, ahora);
  const mismoMes = desde.getMonth() === hasta.getMonth();
  const corto = (dia: Date) => `${dia.getDate()} ${escribir(dia, { month: "short" })}`;
  const largo = (dia: Date) => escribir(dia, { day: "numeric", month: "long" });
  return mismoMes
    ? suelto(`${desde.getDate()}–${corto(hasta)}`, `Del ${desde.getDate()} al ${largo(hasta)}`)
    : suelto(`${corto(desde)} – ${corto(hasta)}`, `Del ${largo(desde)} al ${largo(hasta)}`);
}

/** Cuántos rótulos lleva una tira cerrada. */
export const ROTULOS = 3;

/** El día entero y cuánto falta, para quien no lo ve dibujado; con un contador puesto, cuántos cuentan. */
export function resumenDeTira(tira: Tira, ahora: Date, filtro: AgendaContador | null): string {
  const compromisos = deLaTira(tira);
  const cuando = nombreDeTira(tira, ahora).largo + (tira.dia ? `, ${cuandoToca(tira.dia)}` : "");
  const contador = CONTADORES.find(({ key }) => key === filtro);
  if (!contador) return cuando;
  return `${cuando}: ${cuantos(compromisos, contador.key)} de ${cuantos(compromisos)} ${contador.frase}`;
}

/** Lo que dice la marca, en palabras y algo más fino: distingue la tarea del plazo del pliego. */
export function claseDe(item: PipelineAgendaItem): string {
  const marca = marcaDe(item);
  return (marca === "tarea" || marca === "renovar" ? etiquetaKind(item) : NOMBRE_MARCA[marca]).toLowerCase();
}

/** La ventana en la que se espera el nuevo concurso de un contrato: no es ningún plazo, y se dice. */
export function ventanaDe(item: PipelineAgendaItem): string | null {
  const dias = item.dias_restantes;
  if (item.due_kind !== "relicitacion" || dias == null) return null;
  return dias > 0 ? `ventana desde el ${fechaDeFila(item)}` : `ventana abierta ${cuandoToca(dias)}`;
}

/** El momento que la tira no dice ya: la hora en la de su día, y el día en las que juntan varios. */
export function cuandoDe(item: PipelineAgendaItem, tira: Tira): string | null {
  if (item.due_kind === "relicitacion") return ventanaDe(item);
  if (tira.dia != null) return item.due_hora ? `hasta las ${item.due_hora}` : null;
  const dias = item.dias_restantes;
  if (dias == null || bandaDe(item) === "en_resolucion") return null;
  if (dias === 0) return "venció hoy";
  return dias < 0 ? cuandoToca(dias) : fechaDeFila(item);
}

/** A menos de estos días, el día y el mes solo pueden ser los de un año. */
const SIN_ANIO = 330;

/** Cuándo acaba el contrato, con el año si hace falta; `null` si no se sabe. */
export function finDeContrato(item: PipelineAgendaItem, ahora: Date): string | null {
  const fin = item.fecha_fin_efectiva?.slice(0, 10);
  if (!fin) return null;
  const conAnio = fin < diaISOEnDias(-SIN_ANIO, ahora) || fin > diaISOEnDias(SIN_ANIO, ahora);
  const dia = escribir(diaLocal(fin), { day: "numeric", month: "long", ...(conAnio && { year: "numeric" }) });
  return `${fin < diaISO(ahora) ? "acabó" : "acaba"} el ${dia}`;
}

/** La línea bajo el título de una ficha. Ni la fase ni el cuándo: la ficha los dice aparte. */
export function detalleDe(item: PipelineAgendaItem, ahora: Date): string[] {
  const partes: (string | null | undefined)[] = [];
  if (item.kind === "contrato") {
    partes.push(finDeContrato(item, ahora), origenFechaFin(item.fecha_fin_origen), item.organo);
  } else if (item.hito) {
    partes.push(objetoDe(item), origenDelHito(item.hito));
  } else if (item.kind === "tarea") {
    partes.push(esRevisionDeContrato(item) ? "Obligación del contrato" : null, objetoDe(item), item.organo);
  } else if (esAnticipada(item) || item.kind === "renovacion") {
    partes.push(item.adjudicatario && `Lo tiene ${truncate(item.adjudicatario, 48)}`);
    partes.push(finDeContrato(item, ahora) ?? origenFechaFin(item.fecha_fin_origen), item.organo);
  } else {
    partes.push(cierreDelExpediente(item), item.organo);
  }
  partes.push(item.responsible_name);
  return partes.filter((parte): parte is string => Boolean(parte));
}
