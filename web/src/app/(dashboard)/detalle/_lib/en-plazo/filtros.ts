/**
 * Los filtros de Licitaciones: qué son y qué filas pasan. Cómo viajan en la URL, en
 * `filtros-url.ts`.
 *
 * Se aplican en el navegador porque la pantalla tiene el conjunto entero, también el de
 * las cerradas, y no una página: los recuentos de cada columna son los del mercado y no
 * los de una muestra (ADR-014). Las cerradas son decenas de miles y esto se pregunta por
 * cada una y cada columna: lo que se repite se calcula una vez. Funciones puras, sin React.
 */
import { diaISO, tieneHora } from "@/lib/utils";
import {
  DIMENSION,
  DIMENSIONES,
  esDimension,
  MAGNITUD,
  MAGNITUDES,
  type Columna,
  type Dimension,
  type Magnitud,
} from "./catalogo";
import type { Licitacion } from "./columna";

export { DIMENSIONES, esDimension, MAGNITUDES, type Columna, type Dimension, type Licitacion, type Magnitud };

/** Lo que se quiere dentro y lo que se quiere fuera. */
export interface Corte {
  si: readonly string[];
  no: readonly string[];
}
/** Desde y hasta, los dos incluidos. Los días van en días desde 1970 (`diaNumero`). */
export type Tramo = readonly [number | null, number | null];

export interface Filtros {
  /** Texto libre y etiqueta de favorito: los resuelve el servidor (`use-en-plazo.ts`). */
  q: string;
  etiqueta: string;
  cortes: Readonly<Record<Dimension, Corte>>;
  tramos: Readonly<Record<Magnitud, Tramo>>;
  /** Las columnas que, al acotarlas, conservan también lo que no trae el dato. Sin acotar, es lo único que dejan. */
  conSinDato: readonly Magnitud[];
}

/** El valor de una fila que no trae el dato: también se puede elegir o excluir. */
export const SIN_DATO = "-";

const NADA: Corte = { si: [], no: [] };
const SIN_TRAMO: Tramo = [null, null];

export const SIN_FILTROS: Filtros = {
  q: "",
  etiqueta: "",
  cortes: Object.fromEntries(DIMENSIONES.map((d) => [d, NADA])) as Record<Dimension, Corte>,
  tramos: Object.fromEntries(MAGNITUDES.map((m) => [m, SIN_TRAMO])) as Record<Magnitud, Tramo>,
  conSinDato: [],
};

/** Una licitación con sus valores ya listos para filtrar, repartir y ordenar. */
export interface Fila {
  id: string;
  lic: Licitacion;
  valores: Readonly<Record<Dimension, readonly string[]>>;
  medidas: Readonly<Record<Magnitud, number | null>>;
  /** El instante en que se cierra el plazo, si se publicó con su hora. */
  cierra: number | null;
  /** Todas las provincias de su comunidad: dicen si una elegida la acota o es de otro sitio. */
  provincias: ReadonlySet<string>;
}

const DIA_MS = 86_400_000;

/** `AAAA-MM-DD` a días desde 1970; `null` si no es una fecha. */
export function diaNumero(iso: string | null | undefined): number | null {
  if (!iso || !/^\d{4}-\d{2}-\d{2}$/.test(iso)) return null;
  const ms = Date.parse(`${iso}T00:00:00Z`);
  // `2027-02-31` salta a marzo: no es una fecha.
  return Number.isNaN(ms) || new Date(ms).toISOString().slice(0, 10) !== iso ? null : ms / DIA_MS;
}

export function diaDeNumero(dia: number): string {
  return new Date(dia * DIA_MS).toISOString().slice(0, 10);
}

/** Un cálculo sobre un texto que se repite de una licitación a otra: una vez por texto. */
function unaVez<T>(calcular: (texto: string) => T): (texto: string) => T {
  const hechos = new Map<string, T>();
  return (texto) => {
    let hecho = hechos.get(texto);
    if (hecho === undefined) hechos.set(texto, (hecho = calcular(texto)));
    return hecho;
  };
}

/** El día de un instante, en Madrid: el mismo que cuentan `daysLeft` y el servidor. */
const diaDe = unaVez((fecha): number | null => {
  if (/^\d{4}-\d{2}-\d{2}$/.test(fecha)) return diaNumero(fecha);
  const instante = new Date(fecha);
  return Number.isNaN(instante.getTime()) ? null : diaNumero(diaISO(instante));
});

const SOLO_SIN_DATO: readonly string[] = [SIN_DATO];
const unValor = unaVez((valor) => (valor.trim() ? [valor.trim()] : SOLO_SIN_DATO));

function valoresEn(lic: Licitacion, d: Dimension): readonly string[] {
  const leido = DIMENSION[d].lee(lic);
  if (leido == null) return SOLO_SIN_DATO;
  if (typeof leido === "string") return unValor(leido);
  if (leido.length === 1) return unValor(leido[0]);
  const valores = leido.map((valor) => valor.trim()).filter(Boolean);
  return valores.length ? valores : SOLO_SIN_DATO;
}

function medidaEn(lic: Licitacion, m: Magnitud): number | null {
  const leida = MAGNITUD[m].lee(lic) ?? null;
  return typeof leida === "string" ? diaDe(leida) : leida;
}

const NINGUNA: ReadonlySet<string> = new Set();

/** `Object.fromEntries` sin una pareja por valor: son cuarenta por fila, y las cerradas, decenas de miles. */
function porColumna<C extends Columna, T>(columnas: readonly C[], lee: (columna: C) => T): Record<C, T> {
  const todo = {} as Record<C, T>;
  for (const columna of columnas) todo[columna] = lee(columna);
  return todo;
}

export function aFila(lic: Licitacion, provincias = NINGUNA): Fila {
  return {
    id: lic.id_externo,
    lic,
    valores: porColumna(DIMENSIONES, (d) => valoresEn(lic, d)),
    medidas: porColumna(MAGNITUDES, (m) => medidaEn(lic, m)),
    cierra: lic.fecha_limite && tieneHora(lic.fecha_limite) ? Date.parse(lic.fecha_limite) : null,
    provincias,
  };
}

export const esLugar = (c: Columna) => c === "ccaa" || c === "provincia";

/**
 * La comunidad y la provincia son un solo filtro: una provincia acota la comunidad de la
 * que es («Cataluña», y de ella Barcelona) y se suma a las demás («Madrid o Barcelona»).
 */
function enLugar({ valores, provincias }: Fila, { ccaa, provincia }: Filtros["cortes"]): boolean {
  const entera = ccaa.si.includes(valores.ccaa[0]);
  if (!provincia.si.length) return entera || !ccaa.si.length;
  const [suya] = valores.provincia;
  const elegidas = provincia.si.filter((p) => p !== SIN_DATO);
  const acotada = elegidas.some((p) => p === suya || provincias.has(p));
  if (suya === SIN_DATO && provincia.si.includes(SIN_DATO)) {
    return entera || acotada || (!ccaa.si.length && !elegidas.length);
  }
  return elegidas.includes(suya) || (entera && !acotada && elegidas.length > 0);
}

/** Las columnas que llevan filtro: suelen ser dos o tres de cuarenta. */
const queFiltran = new WeakMap<Filtros, { dimensiones: readonly Dimension[]; magnitudes: readonly Magnitud[] }>();
function lasQueFiltran(filtros: Filtros) {
  let suyas = queFiltran.get(filtros);
  if (!suyas) {
    const conFiltro = (c: Columna) => filtrada(filtros, c);
    suyas = { dimensiones: DIMENSIONES.filter(conFiltro), magnitudes: MAGNITUDES.filter(conFiltro) };
    queFiltran.set(filtros, suyas);
  }
  return suyas;
}

/**
 * ¿Pasa la fila los filtros? Con `salvo`, todos menos el de esa columna: es lo que cuenta
 * su reparto. Del lugar solo se salta lo excluido, porque lo elegido va en las dos columnas.
 */
export function pasa(fila: Fila, filtros: Filtros, salvo?: Columna): boolean {
  if (!enLugar(fila, filtros.cortes)) return false;
  const { dimensiones, magnitudes } = lasQueFiltran(filtros);
  for (const d of dimensiones) {
    if (d === salvo) continue;
    const { si, no } = filtros.cortes[d];
    if (si.length && !esLugar(d) && !fila.valores[d].some((v) => si.includes(v))) return false;
    if (no.length && fila.valores[d].some((v) => no.includes(v))) return false;
  }
  for (const m of magnitudes) {
    if (m === salvo) continue;
    const [desde, hasta] = filtros.tramos[m];
    const v = fila.medidas[m];
    if (v == null) {
      if (filtros.conSinDato.includes(m)) continue;
      return false;
    }
    if (soloSinDato(filtros, m)) return false;
    if ((desde != null && v < desde) || (hasta != null && v > hasta)) return false;
  }
  return true;
}

/** Las que se quedan fuera solo porque no dicen de qué provincia son, y de qué comunidades. */
export function sinDecirProvincia(
  filas: readonly Fila[],
  filtros: Filtros,
): { n: number; comunidades: readonly string[] } | null {
  const { si, no } = filtros.cortes.provincia;
  if (!si.length || si.includes(SIN_DATO) || no.includes(SIN_DATO)) return null;
  const con = conCorte(filtros, "provincia", { si: [...si, SIN_DATO], no });
  const fuera = filas.filter((fila) => fila.valores.provincia[0] === SIN_DATO && pasa(fila, con));
  if (!fuera.length) return null;
  return { n: fuera.length, comunidades: [...new Set(fuera.map((fila) => fila.valores.ccaa[0]))] };
}

// ── Cambiar un filtro ────────────────────────────────────────────────────

export function conCorte(filtros: Filtros, d: Dimension, corte: Corte): Filtros {
  return { ...filtros, cortes: { ...filtros.cortes, [d]: corte } };
}

export function conTramo(filtros: Filtros, m: Magnitud, tramo: Tramo): Filtros {
  const con = { ...filtros, tramos: { ...filtros.tramos, [m]: tramo } };
  // Sin acotar ya salen todas: no hay nada que conservar. Y acotar deja de pedir solo las que no traen el dato.
  return sinAcotar(tramo) || soloSinDato(filtros, m) ? conSinDato(con, m, false) : con;
}

const sinAcotar = ([desde, hasta]: Tramo) => desde == null && hasta == null;

/** ¿Se piden solo las que no traen el dato? */
export const soloSinDato = ({ tramos, conSinDato }: Filtros, m: Magnitud): boolean =>
  conSinDato.includes(m) && sinAcotar(tramos[m]);

export const conSoloSinDato = (filtros: Filtros, m: Magnitud): Filtros =>
  conSinDato(conTramo(filtros, m, SIN_TRAMO), m, true);

/** Al acotar una columna, conservar o no lo que no trae el dato. */
export function conSinDato(filtros: Filtros, m: Magnitud, conservar: boolean): Filtros {
  const otras = filtros.conSinDato.filter((otra) => otra !== m);
  return { ...filtros, conSinDato: conservar ? [...otras, m] : otras };
}

/**
 * Lo que se hace con un valor. `alterna` lo suma a los elegidos o lo suelta;
 * `solo` deja ese y ninguno más; `excluye` lo deja fuera o lo vuelve a admitir.
 */
export function conValor(
  filtros: Filtros,
  d: Dimension,
  valor: string,
  gesto: "alterna" | "solo" | "excluye",
): Filtros {
  const { si, no } = filtros.cortes[d];
  const sinEl = (lista: readonly string[]) => lista.filter((v) => v !== valor);
  if (gesto === "solo") {
    const solo = conCorte(filtros, d, { si: [valor], no: sinEl(no) });
    // Las que no dicen su provincia se quedan en la comunidad elegida: por sí solo no es un sitio.
    if (!esLugar(d) || (d === "provincia" && valor === SIN_DATO)) return solo;
    const otra = d === "ccaa" ? "provincia" : "ccaa";
    return conCorte(solo, otra, { ...filtros.cortes[otra], si: [] });
  }
  if (gesto === "excluye") {
    return conCorte(filtros, d, { si: sinEl(si), no: no.includes(valor) ? sinEl(no) : [...no, valor] });
  }
  return conCorte(filtros, d, { si: si.includes(valor) ? sinEl(si) : [...si, valor], no: sinEl(no) });
}

/** Un filtro puesto: la columna y, en las de valores, si es lo de dentro o lo de fuera. */
export interface Puesto {
  de: Columna | "q" | "etiqueta";
  fuera?: boolean;
}

export function sinPuesto(filtros: Filtros, { de, fuera }: Puesto): Filtros {
  if (de === "q" || de === "etiqueta") return { ...filtros, [de]: "" };
  if (!esDimension(de)) return conTramo(filtros, de, SIN_TRAMO);
  const corte = filtros.cortes[de];
  return conCorte(filtros, de, fuera ? { ...corte, no: [] } : { ...corte, si: [] });
}

export function sinColumna(filtros: Filtros, columna: Columna): Filtros {
  return esDimension(columna) ? conCorte(filtros, columna, NADA) : conTramo(filtros, columna, SIN_TRAMO);
}

/** Sin los de las columnas que ninguna trae: con ellos, la lista a cero diría que no los cumple ninguna. */
export const sinColumnas = (filtros: Filtros, columnas: readonly Columna[]): Filtros =>
  columnas.reduce(sinColumna, filtros);

export function filtrada(filtros: Filtros, columna: Columna): boolean {
  if (esDimension(columna)) {
    const { si, no } = filtros.cortes[columna];
    return si.length + no.length > 0;
  }
  return !sinAcotar(filtros.tramos[columna]) || filtros.conSinDato.includes(columna);
}

export function puestos(filtros: Filtros): Puesto[] {
  const lista: Puesto[] = [];
  if (filtros.q) lista.push({ de: "q" });
  for (const d of DIMENSIONES) {
    if (filtros.cortes[d].si.length) lista.push({ de: d });
    if (filtros.cortes[d].no.length) lista.push({ de: d, fuera: true });
  }
  for (const m of MAGNITUDES) if (filtrada(filtros, m)) lista.push({ de: m });
  if (filtros.etiqueta) lista.push({ de: "etiqueta" });
  return lista;
}
