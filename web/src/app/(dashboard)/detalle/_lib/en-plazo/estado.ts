/**
 * Todo lo que define una vista de la lista: filtros, orden, grupo y columnas. Es lo que
 * va en la URL, lo que se deshace y lo que se guarda con nombre. Funciones puras.
 */
import { FILTER_KEY_PARAMS, filtersToParams, type FilterValues } from "@/lib/filter-params";
import type { Columna, Filtros } from "./filtros";
import { escribirFiltros, leerFiltros, PARAMETROS_FILTROS } from "./filtros-url";
import {
  escribirOrden,
  leerGrupo,
  leerOrden,
  mismoOrden,
  ORDEN_INICIAL,
  type AgruparPor,
  type ColumnaTabla,
  type Orden,
} from "./orden";

/** Las columnas que se pueden enseñar, en el orden en que se ofrecen. «Licitación» va siempre. */
export const COLUMNAS: readonly Columna[] = [
  "tecnologia",
  "ccaa",
  "organo",
  "importe",
  "cierre",
  "score",
  "tipo",
  "procedimiento",
  "estado",
  "provincia",
  "publicacion",
];
export const COLUMNAS_INICIALES: readonly Columna[] = ["tecnologia", "ccaa", "importe", "cierre", "score"];
/** Con la ficha al lado no caben más. */
export const COLUMNAS_CON_FICHA: readonly Columna[] = ["importe", "cierre", "score"];

const ORDENABLES: readonly ColumnaTabla[] = ["titulo", ...COLUMNAS];

export interface Estado {
  filtros: Filtros;
  orden: readonly Orden[];
  grupo: AgruparPor | null;
  columnas: readonly Columna[];
}

export type Params = Readonly<Record<string, string | null>>;

/** Los parámetros de la URL que son de esta pantalla. Los demás (`lic`, `ficha`…) no se tocan. */
export const PARAMETROS: readonly string[] = [...PARAMETROS_FILTROS, "orden", "grupo", "cols"];

function leerColumnas(texto: string | null | undefined): readonly Columna[] {
  if (!texto) return COLUMNAS_INICIALES;
  // `cols=titulo` es «solo el título»: una lista vacía no se distingue de no decir nada.
  return [...new Set(texto.split(","))].filter((c): c is Columna => (COLUMNAS as readonly string[]).includes(c));
}

export function leerEstado(leer: (param: string) => string | null | undefined): Estado {
  return {
    filtros: leerFiltros(leer),
    orden: leerOrden(leer("orden"), ORDENABLES),
    grupo: leerGrupo(leer("grupo")),
    columnas: leerColumnas(leer("cols")),
  };
}

/** Lo que coincide con lo de entrada no viaja: la URL de la pantalla sin tocar está limpia. */
export function escribirEstado({ filtros, orden, grupo, columnas }: Estado): Record<string, string | null> {
  const cols = columnas.join(",");
  return {
    ...escribirFiltros(filtros),
    orden: mismoOrden(orden, ORDEN_INICIAL) ? null : escribirOrden(orden),
    grupo,
    cols: cols === COLUMNAS_INICIALES.join(",") ? null : cols || "titulo",
  };
}

const conValor = (params: Params) =>
  Object.entries(params).filter((par): par is [string, string] => par[1] != null && par[1] !== "");

/** La vista como query string, para guardarla o compararla. */
export const consultaDe = (estado: Estado): string => new URLSearchParams(conValor(escribirEstado(estado))).toString();

/** Qué filas hay y en qué orden. Las columnas no cuentan: poner o quitar una no devuelve la lista arriba. */
export const filasDe = (estado: Estado): string => consultaDe({ ...estado, columnas: COLUMNAS_INICIALES });

export const estadoDeConsulta = (consulta: string): Estado => {
  const params = new URLSearchParams(consulta);
  return leerEstado((p) => params.get(p));
};

const PARAMS_COMUNES = new Set(Object.values(FILTER_KEY_PARAMS).flat());

/** De qué comunidad es cada provincia. */
type ComunidadDe = ReadonlyMap<string, string>;

/**
 * De estos filtros, los que entiende el resto de la API (`GET /licitaciones`, los
 * avisos). Lo excluido, el Score y las columnas no tienen equivalente: se quedan aquí.
 */
export function paramsComunes(filtros: Filtros, comunidadDe: ComunidadDe): Record<string, string> {
  const params = conValor(escribirFiltros(filtros)).filter(([param]) => PARAMS_COMUNES.has(param));
  const comunes: Record<string, string> = Object.fromEntries(params);
  const { ccaa, provincia, ...resto } = comunes;
  if (!ccaa || !provincia) return comunes;
  // Aquí «Madrid o Barcelona» se suman; el resto de la API exige la comunidad y la provincia a la vez.
  const elegidas = ccaa.split(",");
  const suyas = new Set(provincia.split(",").map((p) => comunidadDe.get(p) ?? p));
  // Una comunidad sin ninguna provincia elegida va entera: con las provincias no se puede decir.
  if (!elegidas.every((c) => suyas.has(c))) return { ...resto, ccaa: [...new Set([...elegidas, ...suyas])].join(",") };
  return suyas.size > elegidas.length ? { ...resto, provincia } : comunes;
}

const SOLO_EN_PLAZO: Readonly<Record<string, string>> = {
  // El histórico tiene su filtro de etiqueta, pero no lo lee de la URL.
  etiqueta: "etiqueta",
  tipo: "tipo de contrato",
  organo: "órgano",
  provincia: "provincia",
  cierre_desde: "cierre",
  cierre_hasta: "cierre",
  score_min: "Score",
  score_max: "Score",
  vacios: "«sin dato»",
  sin_importe: "«sin importe»",
};

/** Lo que `paramsComunes` deja atrás, dicho junto al enlace a las cerradas. `null` si no deja nada. */
export function avisoDeCerradas(filtros: Filtros, comunidadDe: ComunidadDe): string | null {
  const comunes = paramsComunes(filtros, comunidadDe);
  const perdidos = conValor(escribirFiltros(filtros))
    // La comunidad solo falta cuando ya la dicen sus provincias.
    .filter(([param]) => !(param in comunes) && param !== "ccaa")
    // Los demás son los `sin_…` de cada columna.
    .map(([param]) => SOLO_EN_PLAZO[param] ?? "exclusiones");
  const nombres = [...new Set(perdidos)];
  const ultimo = nombres.pop();
  return ultimo == null
    ? null
    : `En las cerradas no se aplica el filtro de ${nombres.length ? `${nombres.join(", ")} ni ` : ""}${ultimo}.`;
}

// ── Vistas guardadas ─────────────────────────────────────────────────────

/** Lo que guarda una vista: el ámbito de siempre, que abre cualquier pantalla, y la consulta de esta. */
type VistaGuardada = Partial<FilterValues> & { consulta?: string };

export function vistaDeEstado(estado: Estado, comunidadDe: ComunidadDe): string {
  const { q, tramos } = estado.filtros;
  const comunes = paramsComunes(estado.filtros, comunidadDe);
  const lista = (param: string) => comunes[param]?.split(",") ?? [];
  const vista: VistaGuardada = {
    q,
    rango: { desde: comunes.fecha_desde ?? null, hasta: comunes.fecha_hasta ?? null },
    estados: lista("estado"),
    ccaas: lista("ccaa"),
    tecnologias: lista("tecnologia"),
    importeMin: tramos.importe[0],
    importeMax: tramos.importe[1],
    procedimientos: lista("procedimiento"),
    provincias: lista("provincia"),
    soloAbiertas: true,
    consulta: consultaDe(estado),
  };
  return JSON.stringify(vista);
}

/** La vista guardada, o `null` si no se entiende. Las de antes solo traen el ámbito: orden y columnas, los de entrada. */
export function estadoDeVista(json: string): Estado | null {
  let vista: VistaGuardada | null;
  try {
    vista = JSON.parse(json) as VistaGuardada | null;
  } catch {
    return null;
  }
  if (!vista) return null;
  if (typeof vista.consulta === "string") return estadoDeConsulta(vista.consulta);
  const params = filtersToParams({
    q: vista.q ?? "",
    rango: vista.rango ?? { desde: null, hasta: null },
    estados: vista.estados ?? [],
    ccaas: vista.ccaas ?? [],
    tecnologias: vista.tecnologias ?? [],
    importeMin: vista.importeMin ?? null,
    soloAbiertas: false,
    procedimientos: vista.procedimientos,
    provincias: vista.provincias,
    importeMax: vista.importeMax,
  });
  return leerEstado((p) => params[p]);
}
