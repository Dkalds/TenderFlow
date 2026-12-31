/**
 * A qué concursos llega la empresa, y a cuáles llegaría con algo más.
 *
 * Qué le falta a cada concurso y qué lo resuelve lo dice el servidor
 * (`services/alcance.py`), uno por uno. Aquí solo se cruza con lo que se marca en
 * pantalla: se abre el que tiene resuelta cada cosa que le falta.
 */
import type { Schemas } from "@/lib/api-types";
import { formatNumber } from "@/lib/utils";

export type Alcance = Schemas["AlcanceEmpresa"];
export type Concurso = Schemas["LicitacionAlcance"];
export type Opcion = Schemas["OpcionAlcance"];
export type EstadoVentana = Concurso["estado"] | "encendida";

/** Lo que hace falta para pintar una ventana. */
export type Pintable = Pick<Concurso, "id_externo" | "estado" | "faltan">;

/** Cómo se pinta su ventana con lo marcado puesto. */
export function estadoCon(concurso: Pintable, marcadas: ReadonlySet<string>): EstadoVentana {
  const seAbre =
    concurso.estado === "falta" && concurso.faltan?.every(({ con }) => con?.some((opcion) => marcadas.has(opcion)));
  return seAbre ? "encendida" : concurso.estado;
}

export function seEncienden(concursos: readonly Concurso[], marcadas: ReadonlySet<string>): number {
  return concursos.filter((concurso) => estadoCon(concurso, marcadas) === "encendida").length;
}

export function concursosDe(alcance: Alcance): Concurso[] {
  return (alcance.tecnologias ?? []).flatMap(({ licitaciones }) => licitaciones ?? []);
}

/** Cuántos concursos más abre una opción, contando con las otras ya marcadas. */
export function loQueAbre(concursos: readonly Concurso[], marcadas: ReadonlySet<string>, opcion: string): number {
  const sin = new Set([...marcadas].filter((id) => id !== opcion));
  return seEncienden(concursos, new Set([...sin, opcion])) - seEncienden(concursos, sin);
}

/** El titular de la vista: hasta dónde llega hoy y hasta dónde llegaría. `espera` si depende de quien mira. */
export function titularDeAlcance(
  alcance: Alcance,
  marcadas: ReadonlySet<string>,
): { primera: string; segunda?: string; espera?: boolean } {
  if (!alcance.tecnologias?.length)
    return {
      primera: "¿Qué vende tu empresa?",
      segunda: "Elige tus tecnologías y verás a qué concursos llegas.",
      espera: true,
    };
  if (!alcance.total)
    return {
      primera: "Ahora no hay concursos abiertos de lo tuyo.",
      segunda: "En cuanto se publique uno, encenderá su ventana.",
    };
  const total = formatNumber(alcance.total);
  const hay =
    alcance.total === 1 ? "Hay 1 concurso abierto de lo tuyo." : `Hay ${total} concursos abiertos de lo tuyo.`;
  if (!alcance.declarada)
    return { primera: hay, segunda: "Di qué acredita tu empresa y sabrás a cuántos llegas.", espera: true };
  // Un pliego sin leer o por comprobar no es uno al que no se llegue.
  const frenados = alcance.total - alcance.cumple - alcance.sin_leer - alcance.por_comprobar;
  if (!alcance.cumple && !frenados)
    return {
      primera: hay,
      segunda: alcance.por_comprobar
        ? "Nada te frena todavía, pero lo que piden hay que comprobarlo en el pliego."
        : "Aún no sabemos qué piden sus pliegos.",
    };
  const primera = alcance.cumple
    ? `Puedes presentarte a ${formatNumber(alcance.cumple)} de ${total}.`
    : frenados === alcance.total
      ? `Todavía no llegas a ninguno de los ${total}.`
      : `Te falta algo en ${formatNumber(frenados)} de los ${total}.`;
  const mas = seEncienden(concursosDe(alcance), marcadas);
  if (mas) return { primera, segunda: `Así llegarías a ${formatNumber(alcance.cumple + mas)}.`, espera: true };
  const mejor = alcance.opciones?.[0];
  return mejor?.abre
    ? {
        primera,
        segunda: `Con ${mejor.nombre.replace(/^Un/, "un")}, a ${formatNumber(alcance.cumple + mejor.abre)}.`,
        espera: true,
      }
    : { primera };
}

/** Qué le falta a un edificio, de lo que más concursos cierra a lo que menos. */
export function faltasDe(concursos: readonly Concurso[]): { requisito: string; concursos: number }[] {
  const cuenta = new Map<string, number>();
  for (const { faltan } of concursos)
    for (const requisito of new Set(faltan?.map((falta) => falta.requisito)))
      cuenta.set(requisito, (cuenta.get(requisito) ?? 0) + 1);
  return [...cuenta]
    .map(([requisito, veces]) => ({ requisito, concursos: veces }))
    .sort((a, b) => b.concursos - a.concursos || a.requisito.localeCompare(b.requisito, "es"));
}

export const VENTANA = { ancho: 38, alto: 42 } as const;
const HUECO = { x: 12, y: 14 } as const;
const MARGEN = { x: 17, arriba: 17, abajo: 23 } as const;

/** Un edificio a su tamaño natural: una ventana por concurso, y el más caro arriba. */
export interface Fachada {
  ancho: number;
  alto: number;
  ventanas: readonly { x: number; y: number }[];
}

export function fachadaDe(concursos: number): Fachada {
  const columnas = Math.max(2, Math.round(Math.sqrt(concursos / 1.3)));
  const plantas = Math.max(1, Math.ceil(concursos / columnas));
  const alto = MARGEN.arriba + plantas * VENTANA.alto + (plantas - 1) * HUECO.y + MARGEN.abajo;
  return {
    ancho: 2 * MARGEN.x + columnas * VENTANA.ancho + (columnas - 1) * HUECO.x,
    alto,
    ventanas: Array.from({ length: concursos }, (_, i) => ({
      x: MARGEN.x + (i % columnas) * (VENTANA.ancho + HUECO.x),
      y: alto - MARGEN.abajo - VENTANA.alto - Math.floor(i / columnas) * (VENTANA.alto + HUECO.y),
    })),
  };
}
