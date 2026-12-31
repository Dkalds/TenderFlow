/**
 * Vocabulario visual de la agenda: los tramos que manda el backend, su color,
 * los contadores de la franja y el icono de cada clase de compromiso. Lo que la
 * fila **dice** —título, aviso, día, línea de contexto— está en
 * `agenda-texto.ts`.
 *
 * Ninguna de estas tablas decide *en qué tramo cae* un ítem, *en qué orden* va
 * ni *en qué contador cuenta* — eso viene en `item.banda`, en el orden de la
 * lista y en `item.cuenta_en` desde `GET /pursuits/agenda` (ADR-014). Aquí sólo
 * se traduce a etiqueta, tono e icono.
 *
 * Lo usa también el Resumen (`resumen/_components/tu-dia.tsx`): las dos
 * superficies enseñan las mismas cinco clases de compromiso, y con dos mapas de
 * iconos distintos la misma fila se leía de dos maneras según por dónde
 * entraras. Un solo vocabulario, dos pantallas.
 */

import {
  Bell,
  Briefcase,
  CalendarClock,
  CornerDownRight,
  FileClock,
  RefreshCcw,
  SquareCheck,
  type LucideIcon,
} from "lucide-react";
import type { AgendaKind, PipelineAgendaItem } from "@/hooks/use-pursuits";
import { cn } from "@/lib/utils";

/**
 * Rejilla de la tabla — solo a partir de `md`. Por debajo, ficha en columna.
 *
 * La primera columna lleva el aviso **y** el día («5 d» encima de «jue 15
 * oct»): 88 px es lo que pide «hoy 14:00». La última son 184 px porque la fila
 * por cerrar lleva dos acciones («No nos presentamos» y abrir la ficha); la
 * que más pedía antes era «Preparar renovación», a 150. De `md` a `lg` se
 * aprieta lo demás: al título le quedaban 160 px.
 */
export const GRID =
  "md:grid-cols-[72px_16px_minmax(0,1fr)_80px_184px] md:gap-2 md:px-3.5 lg:grid-cols-[88px_26px_minmax(0,1fr)_96px_184px] lg:gap-3";

/** Tramo en el que la API coloca la fila (`banda`), o su urgencia si no lo dice. */
export type AgendaBanda = NonNullable<PipelineAgendaItem["banda"]>;

/**
 * El tramo de la fila. `banda` es opcional en el contrato: una API anterior al
 * campo no lo manda, y ahí la fila cae en su urgencia, que es donde estaba.
 */
export function bandaDe(item: PipelineAgendaItem): AgendaBanda {
  return item.banda ?? item.urgencia;
}

/**
 * Los tramos, en el orden en que la API ordena la lista: primero lo que aún se
 * puede hacer, después lo que hay que cerrar, después el horizonte y al final
 * lo que solo queda esperar o no tiene fecha.
 *
 * `hint` solo lo llevan los dos tramos que no son un plazo por delante: sin esa
 * línea, «Por cerrar» parecía otro nombre para «Vencidas».
 *
 * El tramo `plazo_pasado` se llama **«Por cerrar»** y no «Plazo pasado»: desde
 * que la API mira el estado del expediente caen en él también las
 * oportunidades sobre una licitación ya resuelta, tengan o no fecha límite. Lo
 * que las une no es el plazo, es lo que toca hacer con ellas.
 */
export const BANDAS: { key: AgendaBanda; label: string; tone: string; hint?: string }[] = [
  { key: "vencida", label: "Vencidas", tone: "text-destructive" },
  { key: "hoy", label: "Hoy", tone: "text-destructive" },
  { key: "semana", label: "Próximos 7 días", tone: "text-warning" },
  {
    key: "plazo_pasado",
    label: "Por cerrar",
    tone: "text-foreground/80",
    hint: "Ya no admiten oferta —el plazo pasó o la licitación está resuelta— y siguen abiertas. Retíralas si no hubo oferta, o registra la presentación en su ficha.",
  },
  { key: "mes", label: "Próximos 30 días", tone: "text-muted-foreground" },
  { key: "despues", label: "Más adelante", tone: "text-muted-foreground" },
  {
    key: "en_resolucion",
    label: "Presentadas, a la espera",
    tone: "text-muted-foreground",
    hint: "La oferta está entregada. Registra el resultado en la ficha cuando se adjudique.",
  },
  { key: "sin_fecha", label: "Sin fecha", tone: "text-muted-foreground" },
];

const CHIP_AMBAR = "bg-warning/10 text-warning";
const CHIP_NEUTRO = "bg-muted-foreground/10 text-muted-foreground";

const CHIP_POR_BANDA: Record<AgendaBanda, string> = {
  vencida: "bg-destructive/10 text-destructive",
  hoy: "bg-destructive/10 text-destructive",
  semana: CHIP_AMBAR,
  // Ni rojo ni ámbar: ya no hay nada que llegue tarde, hay algo que cerrar.
  plazo_pasado: "bg-secondary text-foreground/80",
  mes: "bg-secondary text-foreground/80",
  despues: CHIP_NEUTRO,
  en_resolucion: CHIP_NEUTRO,
  sin_fecha: CHIP_NEUTRO,
};

/** Una ventana de relicitación que ya empezó: está abierta, no llega tarde. */
export function esVentanaAbierta(item: PipelineAgendaItem): boolean {
  return item.due_kind === "relicitacion" && item.dias_restantes != null && item.dias_restantes < 0;
}

/**
 * La oportunidad que se abrió sobre un contrato vivo de otro para llegar a su
 * relicitación. Su expediente está adjudicado, pero de la vez pasada: no se
 * llegó tarde a nada. Cuál lo es lo decide la API, que le pone esa fecha.
 */
export function esAnticipada(item: PipelineAgendaItem): boolean {
  return item.kind === "pursuit" && item.due_kind === "relicitacion";
}

/**
 * Un contrato propio al que le queda más de un mes para su próxima fecha. No hay
 * nada que hacer con él y vive en Cartera: uno que acaba en 2029 no es un
 * compromiso, y listarlo enterraba los que sí.
 */
export function aunNoPideNada(item: PipelineAgendaItem): boolean {
  return item.kind === "contrato" && bandaDe(item) === "despues";
}

/**
 * El pliego no da el día, da la cuenta («10 días hábiles desde…») y la hizo la
 * API. El aviso lleva borde discontinuo; el texto de la fila dice «Calculada».
 */
export function esFechaCalculada(item: PipelineAgendaItem): boolean {
  return item.kind === "hito" && item.hito?.origen_fecha === "calculada";
}

/**
 * Forma del chip de plazo («3 d», «Hoy»): la misma en la fila de la Agenda, en
 * su inspector y en «Tu día» del Resumen, que la escribían con tres radios y dos
 * altos distintos. El color lo pone `claseChip`.
 */
export const FORMA_CHIP_PLAZO =
  "tf-tnum inline-flex h-5 items-center whitespace-nowrap rounded-md px-1.5 text-tf-micro font-semibold";

/** Color del aviso de la fila. */
export function claseChip(item: PipelineAgendaItem): string {
  if (esVentanaAbierta(item)) return CHIP_AMBAR;
  // Un plazo del pliego sin fecha va en el tramo de su oportunidad: heredar
  // también su color diría que vence, y eso es lo que no se sabe.
  if (item.kind === "hito" && item.due_date == null) return CHIP_NEUTRO;
  const color = CHIP_POR_BANDA[bandaDe(item)];
  return esFechaCalculada(item) ? cn(color, "border border-dashed border-current") : color;
}

/**
 * Los dos carriles de la agenda. `compromisos` es lo que la organización ya ha
 * decidido trabajar —plazos, acciones y contratos propios—; `triaje`, lo que
 * las reglas proponen y todavía no ha decidido nadie. Repartir por `kind` no es
 * reordenar: dentro de cada carril las filas conservan el orden del backend.
 */
export type Carril = "compromisos" | "triaje";

export function carrilDe(item: PipelineAgendaItem): Carril {
  return item.kind === "senal" ? "triaje" : "compromisos";
}

/** Un contador de la franja, que además filtra la lista (`item.cuenta_en`). */
export type AgendaContador = NonNullable<PipelineAgendaItem["cuenta_en"]>[number];

/**
 * Los contadores, en el orden de la franja. Qué fila cuenta en cada uno lo
 * decide la API; aquí va el rótulo, cómo se lee detrás de la cifra (`una`, si
 * con una cambia) y el tono de la cifra cuando no es cero.
 */
export const CONTADORES: {
  key: AgendaContador;
  label: string;
  frase: string;
  una?: string;
  tono?: "destructive" | "warning";
}[] = [
  // «Presentar» y no «Plazos»: los demás que fija el pliego también lo son, y
  // este contador —con su importe— es solo el de la oferta.
  // En ámbar, como el tramo «Próximos 7 días» que deja a la vista.
  { key: "plazo_semana", label: "Presentar en 7 días", frase: "por presentar en 7 días", tono: "warning" },
  {
    key: "accion_vencida",
    label: "Acciones hoy o vencidas",
    frase: "acciones vencidas o de hoy",
    una: "acción vencida o de hoy",
    tono: "destructive",
  },
  { key: "go_no_go", label: "Go/No-Go pendientes", frase: "por decidir" },
  { key: "sin_paso", label: "Sin próxima acción", frase: "sin próxima acción", tono: "warning" },
  { key: "plazo_pasado", label: "Por cerrar", frase: "por cerrar", tono: "warning" },
];

export function esContador(valor: string | null): valor is AgendaContador {
  return CONTADORES.some((contador) => contador.key === valor);
}

/**
 * El contrato tiene dos iconos: `Briefcase` cuando lo que vence es el contrato
 * y `RefreshCcw` cuando lo que se abre es su ventana de relicitación — es otra
 * cosa la que hay que hacer, y el icono lo dice antes que el texto. El segundo
 * lo comparte con la renovación anticipada, que espera lo mismo de otro.
 *
 * `anidada` es la tarea que va justo debajo de su oportunidad: la flecha dice
 * de quién es sin repetir el título.
 */
export type IconoAgenda = AgendaKind | "relicitacion" | "anidada";

/**
 * Tabla y no función que devuelva el componente: el compilador de React prohíbe
 * *crear* un componente durante el render (`react-hooks/static-components`), y
 * una llamada que retorna uno cuenta como tal. Con la tabla, el sitio de uso
 * hace `ICONOS[claseDeIcono(item)]` — una lectura, no una creación.
 */
export const ICONOS: Record<IconoAgenda, LucideIcon> = {
  pursuit: CalendarClock,
  hito: FileClock,
  tarea: SquareCheck,
  anidada: CornerDownRight,
  contrato: Briefcase,
  relicitacion: RefreshCcw,
  senal: Bell,
  renovacion: CalendarClock,
};

export function claseDeIcono(item: PipelineAgendaItem): IconoAgenda {
  return item.due_kind === "relicitacion" ? "relicitacion" : item.kind;
}

const ETIQUETA_POR_KIND: Record<AgendaKind, string> = {
  pursuit: "Oportunidad",
  hito: "Plazo del pliego",
  tarea: "Tarea",
  contrato: "Contrato",
  senal: "Señal",
  renovacion: "Renovación",
};

export function etiquetaKind(item: PipelineAgendaItem): string {
  if (esAnticipada(item)) return "Renovación anticipada";
  if (item.due_kind === "relicitacion") return "Relicitación";
  return ETIQUETA_POR_KIND[item.kind];
}

/**
 * Identidad de una fila. Lleva `tarea_id` (o la clave del plazo del pliego)
 * porque una oportunidad y lo suyo comparten `licitacion_id`: sin él, React
 * reutilizaba el nodo de la primera tarea para la segunda y el inspector se
 * quedaba con el detalle anterior. Y `pursuit_id`, porque dos lotes del mismo
 * expediente son dos oportunidades con el mismo pliego.
 */
export function claveDe(item: PipelineAgendaItem): string {
  const propio = item.tarea_id ?? item.hito?.clave ?? "";
  return `${item.kind}:${item.licitacion_id}:${item.pursuit_id ?? ""}:${propio}`;
}

/**
 * La próxima revisión de una obligación de un contrato ganado. Es la única
 * tarea de una oportunidad ganada que manda la API, y no se «completa»: se
 * revisa, que es decir si se cumplió.
 */
export function esRevisionDeContrato(item: PipelineAgendaItem): boolean {
  return item.kind === "tarea" && item.status === "won";
}

/** Dónde vive el compromiso: su oportunidad, su contrato o la ficha del expediente. */
export function destinoDe(item: PipelineAgendaItem): string {
  if (esRevisionDeContrato(item)) {
    return `/oportunidades?vista=cartera&obligaciones=${item.pursuit_id}`;
  }
  const pursuit = item.kind === "contrato" ? (item.renovacion_pursuit_id ?? item.pursuit_id) : item.pursuit_id;
  if (pursuit != null && item.kind !== "senal" && item.kind !== "renovacion") {
    return `/oportunidades/${pursuit}`;
  }
  return `/detalle?lic=${encodeURIComponent(item.licitacion_id)}`;
}

/**
 * Días que se pospone una señal desde la agenda: una semana de trabajo. Vive
 * aquí y no en el componente porque el gesto (el hook) y el botón lo comparten.
 */
export const DIAS_POSPONER = 7;

/**
 * Qué filas de un tramo van pegadas a su oportunidad: los plazos del pliego y
 * las tareas que siguen, sin nada en medio, a su fila. La API las ordena juntas
 * (`_ordenar_agenda`); aquí solo se mira si lo están.
 *
 * Hace falta la fila de la oportunidad **encima**: dos tareas seguidas de una
 * oportunidad que está en otro tramo —o filtrada fuera— no tienen a qué
 * referirse con «de esta oportunidad», y conservan su línea entera.
 */
export function tareasAnidadas(filas: readonly PipelineAgendaItem[]): boolean[] {
  let cabeza: number | null = null;
  return filas.map((item) => {
    const anidada =
      (item.kind === "tarea" || item.kind === "hito") && item.pursuit_id != null && item.pursuit_id === cabeza;
    if (item.kind === "pursuit") cabeza = item.pursuit_id ?? null;
    else if (!anidada) cabeza = null;
    return anidada;
  });
}
