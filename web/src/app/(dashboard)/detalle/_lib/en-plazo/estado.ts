/**
 * Todo lo que define una vista de la lista: si son las abiertas o las cerradas, filtros,
 * orden, grupo y columnas. Es lo que va en la URL, lo que se deshace y lo que se guarda con
 * nombre. Funciones puras.
 */
import { FILTER_KEY_PARAMS, filtersToParams, type FilterValues } from "@/lib/filter-params";
import { plazoDe, type Plazo } from "@/lib/plazo-licitaciones";
import { aplica, COLUMNAS, esColumna, type Columna } from "./catalogo";
import { DE_ENTRADA } from "./entrada";
import { conTramo, type Filtros } from "./filtros";
import { escribirFiltros, leerFiltros, PARAMETROS_FILTROS } from "./filtros-url";
import { leerGrupo, type AgruparPor } from "./grupos";
import { escribirOrden, leerOrden, mismoOrden, type ColumnaTabla, type Orden } from "./orden";

const ORDENABLES: readonly ColumnaTabla[] = ["titulo", ...COLUMNAS];

export interface Estado {
  plazo: Plazo;
  filtros: Filtros;
  orden: readonly Orden[];
  grupo: AgruparPor | null;
  columnas: readonly Columna[];
}

export type Params = Readonly<Record<string, string | null>>;

/** Las columnas que se han elegido para las abiertas, las cerradas o todas, como van en la URL. */
export type ColumnasRecordadas = Readonly<Partial<Record<Plazo, string>>>;

/** Los parámetros de la URL que lee esta pantalla. Los demás (`lic`, `ficha`…) no se tocan; `solo_abiertas`, tampoco. */
export const PARAMETROS: readonly string[] = [
  ...PARAMETROS_FILTROS,
  "plazo",
  "historico",
  "solo_abiertas",
  "orden",
  "grupo",
  "cols",
];

const deEntrada = <T>(lista: readonly T[], deSiempre: readonly T[]) => (lista.length ? lista : deSiempre);

/** Si no se dice qué columnas, las `recordadas` y, sin ellas, las de entrada. */
export function leerEstado(
  leer: (param: string) => string | null | undefined,
  recordadas: ColumnasRecordadas = {},
): Estado {
  const plazo = plazoDe(leer);
  const cols = leer("cols") ?? recordadas[plazo];
  return {
    plazo,
    filtros: leerFiltros(leer),
    orden: deEntrada(leerOrden(leer("orden"), ORDENABLES), DE_ENTRADA[plazo].orden),
    grupo: leerGrupo(leer("grupo")),
    // `cols=titulo` es «solo el título»: una lista vacía no se distingue de no decir nada.
    columnas: cols ? [...new Set(cols.split(","))].filter(esColumna) : DE_ENTRADA[plazo].columnas,
  };
}

/** Lo que coincide con lo de entrada no viaja: la URL de la pantalla sin tocar está limpia. */
export function escribirEstado({ plazo, filtros, orden, grupo, columnas }: Estado): Record<string, string | null> {
  const cols = columnas.join(",");
  const params = escribirFiltros(filtros);
  return {
    ...params,
    plazo: plazo === plazoDe((param) => params[param]) ? null : plazo,
    historico: null,
    orden: mismoOrden(orden, DE_ENTRADA[plazo].orden) ? null : escribirOrden(orden),
    grupo,
    cols: cols === DE_ENTRADA[plazo].columnas.join(",") ? null : cols || "titulo",
  };
}

/** Con otras recordadas, las de entrada hay que decirlas: sin `cols` saldrían esas. */
export function sinRecordadas(params: Params, recordadas: ColumnasRecordadas): Params {
  const plazo = plazoDe((param) => params[param]);
  return params.cols == null && recordadas[plazo] ? { ...params, cols: DE_ENTRADA[plazo].columnas.join() } : params;
}

/**
 * La misma vista con otro plazo y, si se dan, otros filtros. El orden que no se hubiera tocado, el
 * de entrada del nuevo; las columnas, también, o las que se recuerden de él. «Que cierren desde
 * hoy», con lo que enlazan otras pantallas, no acota nada entre las abiertas, y entre las cerradas
 * las dejaría casi sin ninguna.
 */
export function conPlazo(
  estado: Estado,
  plazo: Plazo,
  hoy: number,
  filtros = estado.filtros,
  recordadas: ColumnasRecordadas = {},
): Estado {
  const [desde, tope] = estado.filtros.tramos.cierre;
  const [nuevo, hasta] = filtros.tramos.cierre;
  // El heredado, no el que se acaba de pedir: «cerradas hoy».
  const elMismo = nuevo === desde && hasta === tope;
  const sobra = estado.plazo === "abiertas" && desde != null && desde <= hoy && elMismo;
  const suyos = sobra ? conTramo(filtros, "cierre", [null, hasta]) : filtros;
  const { cols, ...resto } = escribirEstado({ ...estado, filtros: suyos });
  // Las que se recuerdan de un plazo son suyas: no se van al otro.
  const params: Params = { ...resto, plazo, cols: cols === recordadas[estado.plazo] ? null : cols };
  return leerEstado((param) => params[param], recordadas);
}

/**
 * La vista sin lo que no trae ninguna de las que enseña: ordenar las cerradas por Score no
 * las ordena. La URL lo guarda, y al volver a las abiertas sigue ahí. Los filtros se quitan
 * aparte (`useMesa`), que se avisa de cuáles.
 */
export function loQueAplica(estado: Estado): Estado {
  const { plazo, grupo } = estado;
  const orden = estado.orden.filter(({ por }) => por === "titulo" || aplica(por, plazo));
  const columnas = estado.columnas.filter((columna) => aplica(columna, plazo));
  return {
    ...estado,
    orden: deEntrada(orden, DE_ENTRADA[plazo].orden),
    grupo: grupo && aplica(grupo, plazo) ? grupo : null,
    // Sin ninguna porque se quitaron todas, es «solo el título».
    columnas: estado.columnas.length ? deEntrada(columnas, DE_ENTRADA[plazo].columnas) : columnas,
  };
}

const conValor = (params: Params) =>
  Object.entries(params).filter((par): par is [string, string] => par[1] != null && par[1] !== "");

/** La vista como query string, para guardarla o compararla. */
export const consultaDe = (estado: Estado): string => new URLSearchParams(conValor(escribirEstado(estado))).toString();

/** Qué filas hay y en qué orden. Las columnas no cuentan: poner o quitar una no devuelve la lista arriba. */
export const filasDe = (estado: Estado): string =>
  consultaDe({ ...estado, columnas: DE_ENTRADA[estado.plazo].columnas });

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
    soloAbiertas: estado.plazo === "abiertas",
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
