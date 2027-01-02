/**
 * Lo que dice la agenda por días: el titular, los nombres de los días y las
 * líneas de cada fila. Solo redacta: el tramo y los días vienen de la API
 * (ADR-014), y lo que ya escribía la lista se toma de `agenda-texto.ts`.
 *
 * Los nombres de órgano van sin artículo y detrás de un punto («Presentar la
 * oferta · Ministerio de Hacienda»): «al» o «a la» no se puede acertar siempre.
 */

import { cuandoToca } from "@/components/pursuits/pursuit-presenters";
import type { PipelineAgendaItem } from "@/hooks/use-pursuits";
import { separarFormula } from "@/lib/formula-titulo";
import { seEspera } from "@/lib/relicitacion";
import { diaISO, diaISOEnDias, formatCompactCurrency, formatDia, formatNumber, truncate } from "@/lib/utils";
import { claseDeIcono, esRevisionDeContrato } from "../agenda/agenda-meta";
import { cierreDelExpediente, origenDelHito, origenFechaFin, tituloDe } from "../agenda/agenda-texto";
import { type Bloque, claseDeFila, contar, delDia, DIAS_TIRA } from "./reparto";

const conMayuscula = (texto: string) => texto.charAt(0).toUpperCase() + texto.slice(1);

const PALABRAS = ["", "una", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve"];
/** Hasta nueve, con letra. Todo lo que se cuenta aquí es femenino salvo el plazo. */
const cifra = (n: number) => PALABRAS[n] ?? formatNumber(n);
const plural = (n: number, uno: string, varios: string) => `${n === 1 ? uno : varios}`;
const enLista = (partes: string[]) => new Intl.ListFormat("es", { type: "conjunction" }).format(partes);

/** «miércoles 6». */
const diaYNumero = (dias: number, ahora: Date) =>
  formatDia(diaISOEnDias(dias, ahora), { weekday: "long", day: "numeric" });

/** «20 de enero», con el año solo si queda tan lejos que cabría la duda: en diciembre, enero es el que viene. */
function diaYMes(iso: string, ahora: Date): string {
  const dia = iso.slice(0, 10);
  const lejos = Math.abs(Date.parse(dia) - ahora.getTime()) > 330 * 86_400_000;
  return formatDia(dia, { day: "numeric", month: "long", ...(lejos && { year: "numeric" }) });
}

/** El momento dentro de una frase: «hoy», «mañana», «el miércoles 6», «el 20 de enero». */
function cuando(item: PipelineAgendaItem, ahora: Date): string | null {
  const dias = item.dias_restantes;
  if (dias == null) return null;
  const dia =
    dias === 0 || dias === 1
      ? cuandoToca(dias)
      : `el ${dias > 0 && dias < DIAS_TIRA ? diaYNumero(dias, ahora) : diaYMes(diaISOEnDias(dias, ahora), ahora)}`;
  return item.due_hora ? `${dia} a las ${item.due_hora}` : dia;
}

/** «Del 1 al 7 de enero», o con los dos meses si cambia en medio. */
export function rangoDeFechas(desde: number, hasta: number, ahora: Date): string {
  const [a, b] = [diaISOEnDias(desde, ahora), diaISOEnDias(hasta, ahora)];
  const fin = formatDia(b, { day: "numeric", month: "long" });
  const mismoMes = a.slice(0, 7) === b.slice(0, 7);
  return `Del ${formatDia(a, { day: "numeric", ...(!mismoMes && { month: "long" }) })} al ${fin}`;
}

export function textoDelHueco(desde: number, hasta: number, ahora: Date): string {
  if (desde === hasta) return `Nada el ${diaYNumero(desde, ahora)}`;
  return `Nada del ${diaYNumero(desde, ahora)} al ${diaYNumero(hasta, ahora)}`;
}

/** Qué es lo próximo cuando hoy no hay nada. */
export function loSiguiente(bloques: readonly Bloque[], ahora: Date): string | null {
  const proximo = bloques.find((bloque) => bloque.tipo === "dia" && bloque.dia > 0);
  if (proximo?.tipo !== "dia") return null;
  const fila = { ...proximo.filas[0], dias_restantes: proximo.dia, due_hora: null };
  return `Lo siguiente, ${cuando(fila, ahora)}.`;
}

/** El rótulo de un día de la lista y lo que va debajo. */
export function nombreDelDia(dia: number, ahora: Date): { titulo: string; detalle: string } {
  const iso = diaISOEnDias(dia, ahora);
  if (dia === 0) {
    return { titulo: "Hoy", detalle: conMayuscula(`${diaYNumero(0, ahora)} de ${formatDia(iso, { month: "long" })}`) };
  }
  if (dia === 1) return { titulo: "Mañana", detalle: conMayuscula(diaYNumero(1, ahora)) };
  return {
    titulo: dia < DIAS_TIRA ? conMayuscula(diaYNumero(dia, ahora)) : diaYMes(iso, ahora),
    detalle: conMayuscula(cuandoToca(dia)),
  };
}

/** Un día de la tira: el rótulo corto que se ve y el entero que se oye. */
export function diaDeLaTira(dia: number, ahora: Date) {
  const iso = diaISOEnDias(dia, ahora);
  const semana = formatDia(iso, { weekday: "long" });
  return {
    corta: formatDia(iso, { weekday: "short" }),
    larga: dia === 0 ? `Hoy, ${semana}` : conMayuscula(semana),
    numero: formatDia(iso, { day: "numeric" }),
    mes: formatDia(iso, { month: "long" }),
  };
}

export interface Titular {
  primera: string;
  segunda: string;
  frase: string | null;
  /** La primera de la semana que sigue sin decidir, y qué le pasa. */
  urge: { item: PipelineAgendaItem; pie: string } | null;
}

const esLicitacion = (item: PipelineAgendaItem) => ["decidir", "presentar"].includes(claseDeFila(item));

/** El órgano o, si no consta, lo que se compra. */
function deQuien(item: PipelineAgendaItem): string {
  return item.organo ?? truncate(separarFormula(item.titulo ?? item.licitacion_id).resto, 80);
}

/** Lo que dice la banda: qué hay hoy y qué cierra en siete días, con la cuenta que hace la API (`cuenta_en`). */
export function titularDe(filas: readonly PipelineAgendaItem[], importe: number | undefined, ahora: Date): Titular {
  const deHoy = delDia(filas, 0);
  const hoy = contar(deHoy);
  // Recurrir o el preaviso de una prórroga no salen del pliego, sino de la ley.
  const delPliego = deHoy.some((item) => item.due_kind === "plazo_legal") ? "" : " del pliego";
  const atrasadas = filas.filter(
    (item) => claseDeFila(item) === "tarea" && item.dias_restantes != null && item.dias_restantes < 0,
  ).length;
  const cierranHoy = hoy.decidir + hoy.presentar;

  const trabajo = [
    hoy.plazo > 0 && `${hoy.plazo === 1 ? "un" : cifra(hoy.plazo)} ${plural(hoy.plazo, "plazo", "plazos")}${delPliego}`,
    hoy.tarea > 0 && `${cifra(hoy.tarea)} ${plural(hoy.tarea, "tarea", "tareas")}`,
    // «Dos tareas y una atrasada»: con tareas delante, la palabra no se repite.
    atrasadas > 0 &&
      `${cifra(atrasadas)} ${hoy.tarea ? "" : `${plural(atrasadas, "tarea", "tareas")} `}${plural(atrasadas, "atrasada", "atrasadas")}`,
  ].filter((parte): parte is string => Boolean(parte));
  const primera =
    cierranHoy > 0
      ? [
          `Hoy ${plural(cierranHoy, "cierra", "cierran")} ${cifra(cierranHoy)} ${plural(cierranHoy, "licitación", "licitaciones")}.`,
          trabajo.length > 0 && `${conMayuscula(enLista(trabajo))}.`,
        ]
          .filter(Boolean)
          .join(" ")
      : `Hoy, ${trabajo.length > 0 ? enLista(trabajo) : "nada pendiente"}.`;

  const semana = filas
    .filter((item) => pertenece(item))
    .sort((a, b) => claveDeCierre(a).localeCompare(claveDeCierre(b)));
  const otras = semana.length - cierranHoy;
  const segunda =
    otras <= 0
      ? `En siete días no cierra ninguna${cierranHoy > 0 ? " más" : ""}.`
      : `En siete días ${plural(otras, "cierra", "cierran")} ${
          cierranHoy > 0
            ? `${plural(otras, "otra", "otras")}${otras > 1 ? ` ${cifra(otras)}` : ""}`
            : `${cifra(otras)} ${plural(otras, "licitación", "licitaciones")}`
        }.`;

  const urge = semana.find((item) => claseDeFila(item) === "decidir");
  return {
    primera,
    segunda,
    frase: fraseDe(semana, importe, ahora) ?? laSiguiente(filas, ahora),
    urge: urge ? { item: urge, pie: `${deQuien(urge)} cierra ${cuando(urge, ahora)} y aún está sin decidir.` } : null,
  };
}

const pertenece = (item: PipelineAgendaItem) => (item.cuenta_en ?? []).includes("plazo_semana");
const claveDeCierre = (item: PipelineAgendaItem) => `${item.due_date ?? "9999"} ${item.due_hora ?? "24:00"}`;

/** «Dos ofertas por presentar y una por decidir, con 2,6 M € en juego. La primera en cerrar: …». */
function fraseDe(semana: readonly PipelineAgendaItem[], importe: number | undefined, ahora: Date): string | null {
  if (semana.length === 0) return null;
  const { presentar, decidir } = contar(semana);
  const partes = [
    presentar > 0 && `${cifra(presentar)} ${plural(presentar, "oferta", "ofertas")} por presentar`,
    decidir > 0 &&
      `${cifra(decidir)} ${presentar ? "" : `${plural(decidir, "licitación", "licitaciones")} `}por decidir`,
  ].filter((parte): parte is string => Boolean(parte));
  // La API suma como cero lo que no tiene la base sin IVA: «con 0 € en juego» sería
  // falso, y una suma a la que le faltan ofertas lo dice.
  const fuera = semana.filter(({ importe_eur }) => !importe_eur).length;
  const dinero = importe
    ? `, con ${formatCompactCurrency(importe)} en juego${fuera ? ` (sin contar ${cifra(fuera)})` : ""}`
    : "";
  const cual = `${deQuien(semana[0])}, ${cuando(semana[0], ahora)}.`;
  const inicio = conMayuscula(enLista(partes)) + dinero;
  return semana.length === 1 ? `${inicio}: ${cual}` : `${inicio}. La primera en cerrar: ${cual}`;
}

/** Sin nada que cierre en siete días, lo primero que viene después. */
function laSiguiente(filas: readonly PipelineAgendaItem[], ahora: Date): string | null {
  const siguiente = filas
    .filter((item) => esLicitacion(item) && (item.dias_restantes ?? 0) > 0)
    .sort((a, b) => claveDeCierre(a).localeCompare(claveDeCierre(b)))[0];
  return siguiente ? `La siguiente en cerrar: ${deQuien(siguiente)}, ${cuando(siguiente, ahora)}.` : null;
}

const objetoDe = (item: PipelineAgendaItem) => separarFormula(item.titulo ?? item.licitacion_id).resto;

/** Qué hay que hacer. En una licitación, con el nombre de quién es. */
export function tituloDeFila(item: PipelineAgendaItem): string {
  const clase = claseDeFila(item);
  if (clase === "presentar") return `Presentar la oferta · ${deQuien(item)}`;
  if (clase === "decidir") return `Decidir si te presentas · ${deQuien(item)}`;
  if (clase === "responder") return `¿Presentasteis la oferta? · ${deQuien(item)}`;
  return tituloDe(item);
}

/**
 * La línea bajo el título: lo que se compra y lo que le falta a una oferta; de qué
 * oferta es una tarea, y cuándo cierra (`oferta`, si está en la agenda).
 */
export function contextoDeFila(
  item: PipelineAgendaItem,
  { oferta, conResponsable, ahora }: { oferta?: PipelineAgendaItem; conResponsable: boolean; ahora: Date },
): string {
  const clase = claseDeFila(item);
  const partes: (string | null | undefined | false)[] = [];
  if (clase === "tarea" || clase === "plazo") {
    partes.push(esRevisionDeContrato(item) && "Obligación del contrato", deQuien(item));
    const cierra = oferta && ["decidir", "presentar"].includes(claseDeFila(oferta)) ? cuando(oferta, ahora) : null;
    if (item.hito) partes.push(origenDelHito(item.hito));
    else partes.push(cierra && `cierra ${cierra}`);
  } else {
    partes.push(item.organo && objetoDe(item));
    if (clase === "responder") partes.push(cierreDelExpediente(item) ?? acaboEl(item, ahora));
    else if (item.cuenta_en?.includes("sin_paso")) partes.push("Sin próxima tarea");
    else if (item.tareas_abiertas) {
      const n = item.tareas_abiertas;
      partes.push(`${plural(n, "Queda", "Quedan")} ${formatNumber(n)} ${plural(n, "tarea", "tareas")}`);
    }
  }
  partes.push(conResponsable && item.responsible_name && `La lleva ${item.responsible_name}`);
  return partes.filter(Boolean).join(" · ");
}

function acaboEl(item: PipelineAgendaItem, ahora: Date): string | null {
  return item.due_date ? `El plazo acabó el ${diaYMes(item.due_date, ahora)}` : null;
}

/** Lo que el bloque no dice ya: la hora de cierre o, en «Atrasado», cuánto hace. */
export function momentoDeFila(item: PipelineAgendaItem): string | null {
  const dias = item.dias_restantes;
  if (claseDeFila(item) === "responder" || dias == null) return null;
  if (dias < 0) return `venció ${cuandoToca(dias)}`;
  return item.due_hora ? `hasta las ${item.due_hora}` : null;
}

/** Cuándo acaba el contrato; `null` si no se sabe. */
export function finDeContrato(item: PipelineAgendaItem, ahora: Date): string | null {
  const fin = item.fecha_fin_efectiva;
  if (!fin) return null;
  // «Debía» y no «acabó»: puede seguir en prórroga sin que se haya publicado.
  return `${fin.slice(0, 10) < diaISO(ahora) ? "Debía acabar" : "Acaba"} el ${diaYMes(fin, ahora)}`;
}

/** Lo que toca con el nuevo concurso de un contrato, y cuándo; `null` si no hay día que esperar. */
function delNuevoConcurso(item: PipelineAgendaItem, ahora: Date): string | null {
  const dias = item.dias_restantes;
  if (claseDeIcono(item) !== "relicitacion") return null;
  if (item.relicitacion_licitacion_id) {
    return `El nuevo concurso ya ha salido${dias == null ? "" : ` y cierra ${cuando(item, ahora)}`}`;
  }
  if (dias == null) return null;
  const preparar = dias > 0 ? `Prepáralo desde ${cuando(item, ahora)}` : "Toca prepararlo ya";
  const espera = seEspera(item, diaISO(ahora));
  return espera ? `El nuevo concurso ${espera} · ${preparar}` : preparar;
}

/** La línea de un contrato por renovar: qué toca con el nuevo concurso, cuándo acaba y si la fecha es estimada. */
export function contextoDeContrato(item: PipelineAgendaItem, ahora: Date): string {
  return [
    delNuevoConcurso(item, ahora),
    finDeContrato(item, ahora),
    item.fecha_fin_origen !== "publicada" && item.fecha_fin_origen !== "real" && origenFechaFin(item.fecha_fin_origen),
    item.kind !== "contrato" && item.adjudicatario && `Lo tiene ${truncate(item.adjudicatario, 48)}`,
  ]
    .filter(Boolean)
    .join(" · ");
}
