import type { PipelineAgendaItem, PursuitStatus } from "@/hooks/use-pursuits";
import type { LicitacionSummary, ScoredOpportunity } from "@/lib/api-types";
import { nombreCortoOrgano } from "@/lib/organo";
import { daysLeft, diaISO, diaISOEnDias, formatHoraMinuto, tieneHora, ZONA_ES } from "@/lib/utils";

/** De quién es una licitación con nombre en la carta: de tu equipo, del Radar o del mercado. */
export type Clase = "tuya" | "parati" | "otra";

export interface Cierre {
  id: string;
  clase: Clase;
  /** Días naturales desde hoy. */
  dias: number;
  /** El día del cierre, `AAAA-MM-DD`. */
  dia: string;
  hora: string | null;
  titulo: string;
  organo: string;
  /** Como se le conoce, para donde no cabe el nombre oficial. */
  corto: string;
  ccaa: string | null;
  importe: number | null;
  href: string;
  fase?: PursuitStatus;
  /** Tuya y sin Go/No-Go. */
  porDecidir?: boolean;
  score?: number;
  banda?: string;
  publicada?: string | null;
  /** Va en la carta sin rótulo ni puntuación: cuál es lo dice la ficha. */
  sinNombre?: boolean;
}

/** Cuántas marcas con nombre lleva la carta: con más, los rótulos se comen el mapa. */
const MAX_TUYAS = 8;
const MAX_PARA_TI = 3;

/** Los días de la carta, contando hoy: el horizonte de sus curvas. */
export const DIAS_EN_CARTA = 30;

/** El instante con el que se cuentan los días de `hoy`, que lo dice la API. */
const mediodia = (hoy: string) => Date.parse(`${hoy}T12:00:00Z`);

/**
 * El día es el del texto, como lo agrupa la API en los puntos del mapa; si en España
 * esa hora ya cae en otro, se calla la hora (`hora_local_de_plazo`, en `shared/dates.py`).
 */
function plazo(fecha: string | null | undefined, hoy: string): Pick<Cierre, "dias" | "dia" | "hora"> | null {
  const dia = fecha?.slice(0, 10);
  const dias = daysLeft(dia, mediodia(hoy));
  if (!fecha || !dia || dias == null || dias < 0) return null;
  const conHora = tieneHora(fecha) && diaISO(new Date(fecha)) === dia;
  return { dias, dia, hora: conHora ? formatHoraMinuto(fecha, "es-ES", ZONA_ES) : null };
}

/** Cierra hoy, pero a una hora que ya pasó. */
const yaCerro = (fecha: string | null | undefined, ahora: number) =>
  fecha != null && tieneHora(fecha) && Date.parse(fecha) <= ahora;

export const SIN_ORGANO = "Órgano sin publicar";

const identidad = (organo: string | null | undefined, titulo: string | null | undefined, id: string) => {
  const entero = organo?.trim() || SIN_ORGANO;
  return { id, titulo: titulo?.trim() || id, organo: entero, corto: nombreCortoOrgano(entero) };
};

const porCierre = (a: Cierre, b: Cierre) => a.dias - b.dias || (a.hora ?? "24:00").localeCompare(b.hora ?? "24:00");

/**
 * Ya presentada, vencida hoy hace una hora (la banda lo sabe y la fecha no) o con
 * un No-Go: no se pide ni que se decida ni que se presente.
 */
const despachada = ({ banda, decision }: PipelineAgendaItem) =>
  banda === "plazo_pasado" || banda === "en_resolucion" || decision === "no_go";

/** Cuándo cierra una oportunidad. La que espera un nuevo concurso lleva la fecha de prepararlo, que no es un cierre. */
const cierreDe = ({ kind, due_kind, due_date }: PipelineAgendaItem, hoy: string) =>
  kind === "pursuit" && due_kind !== "relicitacion" ? plazo(due_date?.slice(0, 10), hoy) : null;

/**
 * Lo de tu equipo que cierra de hoy en adelante y ya no espera nada de ti: cada licitación
 * y sus días. `cuenta` si es una de las que cierran ese día y sigue siendo tuya: ni la
 * descartaste ni está cerrado su expediente, que el mercado ya no cuenta.
 */
export const despachadasDe = (items: readonly PipelineAgendaItem[], hoy: string) =>
  items.flatMap((item) => {
    const cuando = cierreDe(item, hoy);
    if (!cuando || !despachada(item)) return [];
    return [
      {
        id: item.licitacion_id,
        dias: cuando.dias,
        cuenta: item.decision !== "no_go" && !item.expediente_cerrado,
      },
    ];
  });

/** Tus oportunidades que aún admiten oferta, por orden de cierre. Dos lotes de la misma licitación son una. */
export function tuyasDe(items: readonly PipelineAgendaItem[], hoy: string): Cierre[] {
  const vistas = new Set<string>();
  return items
    .flatMap((item): Cierre[] => {
      const cuando = cierreDe(item, hoy);
      if (!cuando || vistas.has(item.licitacion_id) || despachada(item)) return [];
      vistas.add(item.licitacion_id);
      return [
        {
          ...identidad(item.organo, item.titulo, item.licitacion_id),
          ...cuando,
          clase: "tuya",
          hora: item.due_hora ?? null,
          ccaa: item.ccaa,
          // `importe_eur` viene vacío si no consta que sea la base sin IVA.
          importe: item.importe_publicado ?? null,
          href: `/oportunidades/${item.pursuit_id}`,
          fase: item.status ?? undefined,
          porDecidir: item.decision === "pending",
        },
      ];
    })
    .sort(porCierre);
}

/** Lo que el Radar no sabe filtrar y la carta sí: sin comprobarlo no se enseña una licitación fuera del ámbito. */
export interface AmbitoRadar {
  ccaas: readonly string[];
  importeMin: number | null;
  importeMax: number | null;
  /** Entre qué días se publicaron, los dos incluidos. */
  publicadas: { desde: string | null; hasta: string | null };
  /** Hay un filtro que no se puede comprobar con lo que trae el Radar. */
  incomprobable: boolean;
}

/**
 * Lo mejor del Radar que está en plazo, en su orden y sin lo que el equipo ya tiene o tú
 * sigues, como su bandeja: todas las calientes o, si no llegan a tres, las tres primeras.
 */
export function paraTiDe(
  items: readonly ScoredOpportunity[],
  delEquipo: ReadonlySet<string>,
  seguidas: ReadonlySet<string>,
  hoy: string,
  { ccaas, importeMin, importeMax, publicadas, incomprobable }: AmbitoRadar,
  ahora = Date.now(),
): Cierre[] {
  if (incomprobable) return [];
  return items
    .flatMap((item): Cierre[] => {
      const cuando = plazo(item.fecha_limite, hoy);
      if (!cuando || yaCerro(item.fecha_limite, ahora)) return [];
      if (delEquipo.has(item.id_externo) || seguidas.has(item.id_externo)) return [];
      if (ccaas.length > 0 && !ccaas.includes(item.ccaa ?? "")) return [];
      if (importeMin != null && (item.importe == null || item.importe < importeMin)) return [];
      if (importeMax != null && (item.importe == null || item.importe > importeMax)) return [];
      // Como texto, igual que la API: así el mapa y «Para ti» cuentan las mismas.
      const publicada = item.fecha_publicacion;
      if (publicadas.desde && (!publicada || publicada < publicadas.desde)) return [];
      if (publicadas.hasta && (!publicada || publicada > publicadas.hasta)) return [];
      return [
        {
          ...identidad(item.organo_contratacion, item.titulo, item.id_externo),
          ...cuando,
          clase: "parati",
          ccaa: item.ccaa ?? null,
          importe: item.importe ?? null,
          href: `/radar?fila=${encodeURIComponent(item.id_externo)}`,
          score: item.score,
          banda: item.band,
        },
      ];
    })
    .filter(({ banda }, i) => i < MAX_PARA_TI || banda === "Caliente");
}

/** Con pocas licitaciones en plazo cada una lleva su nombre. Las del equipo no son del mercado, ni ya despachadas. */
export function otrasDe(
  items: readonly LicitacionSummary[],
  delEquipo: ReadonlySet<string>,
  paraTi: readonly Cierre[],
  hoy: string,
  ahora = Date.now(),
): Cierre[] {
  return items.flatMap((item): Cierre[] => {
    const cuando = plazo(item.fecha_limite, hoy);
    if (!cuando || yaCerro(item.fecha_limite, ahora)) return [];
    if (delEquipo.has(item.id_externo) || paraTi.some(({ id }) => id === item.id_externo)) return [];
    return [
      {
        ...identidad(item.organo_contratacion, item.titulo, item.id_externo),
        ...cuando,
        clase: "otra",
        ccaa: item.ccaa ?? null,
        // Un cero es que la fuente no lo dio, como en la agenda y en el Radar.
        importe: item.importe || null,
        href: `/detalle?lic=${encodeURIComponent(item.id_externo)}`,
        publicada: item.fecha_publicacion,
      },
    ];
  });
}

/**
 * Lo que se puede elegir en la carta, en el orden en que elige sitio: lo tuyo, lo del Radar
 * y el resto. De lo del Radar solo llevan nombre las primeras, salvo con `pocas` en plazo.
 */
export const marcasDe = (
  tuyas: readonly Cierre[],
  paraTi: readonly Cierre[],
  otras: readonly Cierre[],
  pocas = false,
): Cierre[] => [
  ...tuyas.slice(0, MAX_TUYAS),
  ...paraTi.map((cierre, i) => ({ ...cierre, sinNombre: !pocas && i >= MAX_PARA_TI })),
  ...otras,
];

/** Un día en el que cierra algo. */
export interface DiaDeCierres {
  /** Días desde hoy. */
  dia: number;
  fecha: string;
  count: number;
}

export const diasDesde = (hoy: string, fecha: string) => daysLeft(fecha, mediodia(hoy)) ?? 0;

/** Los días con cierres, en orden. */
export const diasDeCierres = (dias: readonly { fecha: string; count: number }[], hoy: string): DiaDeCierres[] =>
  dias.filter(({ count }) => count > 0).map(({ fecha, count }) => ({ dia: diasDesde(hoy, fecha), fecha, count }));

/** El día que cae `dias` después de `hoy`. */
export const diaTras = (hoy: string, dias: number) => diaISOEnDias(dias, mediodia(hoy));
