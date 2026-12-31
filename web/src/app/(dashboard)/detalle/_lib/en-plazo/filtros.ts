/**
 * Los filtros de Licitaciones sobre lo que está en plazo: qué son, qué filas
 * pasan y cómo viajan en la URL.
 *
 * Se aplican en el navegador porque la pantalla tiene el conjunto entero
 * (`GET /licitaciones/en-plazo`), no una página: los recuentos de cada columna son
 * los del mercado en plazo y no una muestra (ADR-014). Funciones puras, sin React.
 */
import type { Schemas } from "@/lib/api-types";
import { importeDeUrl } from "@/lib/filter-params";
import { diaISO } from "@/lib/utils";

/** Columnas que se filtran eligiendo valores, dentro o fuera. */
export const DIMENSIONES = ["tecnologia", "ccaa", "organo", "tipo", "procedimiento", "estado", "provincia"] as const;
/** Columnas que se filtran con un tramo. */
export const MAGNITUDES = ["importe", "cierre", "score", "publicacion"] as const;

export type Dimension = (typeof DIMENSIONES)[number];
export type Magnitud = (typeof MAGNITUDES)[number];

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
  /** Al acotar por importe, conservar las que no lo publican. */
  conSinImporte: boolean;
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
  conSinImporte: false,
};

export type LicitacionEnPlazo = Schemas["LicitacionEnPlazo"];

/** Una licitación con sus valores ya listos para filtrar, repartir y ordenar. */
export interface Fila {
  id: string;
  lic: LicitacionEnPlazo;
  valores: Readonly<Record<Dimension, readonly string[]>>;
  medidas: Readonly<Record<Magnitud, number | null>>;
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

/** El día de un instante, en Madrid: el mismo que cuentan `daysLeft` y el servidor. */
function diaDe(fecha: string | null | undefined): number | null {
  if (!fecha) return null;
  if (/^\d{4}-\d{2}-\d{2}$/.test(fecha)) return diaNumero(fecha);
  const instante = new Date(fecha);
  return Number.isNaN(instante.getTime()) ? null : diaNumero(diaISO(instante));
}

const uno = (valor: string | null | undefined): readonly string[] => [valor?.trim() || SIN_DATO];

export function aFila(lic: LicitacionEnPlazo): Fila {
  const tecnologias = (lic.tecnologia ?? "")
    .split(",")
    .map((t) => t.trim())
    .filter(Boolean);
  return {
    id: lic.id_externo,
    lic,
    valores: {
      tecnologia: tecnologias.length ? tecnologias : [SIN_DATO],
      ccaa: uno(lic.ccaa),
      organo: uno(lic.organo_contratacion),
      tipo: uno(lic.tipo_contrato),
      procedimiento: uno(lic.procedimiento),
      estado: uno(lic.estado),
      provincia: uno(lic.provincia),
    },
    medidas: {
      importe: lic.importe ?? null,
      cierre: diaDe(lic.fecha_limite),
      score: lic.score ?? null,
      publicacion: diaDe(lic.fecha_publicacion),
    },
  };
}

export type Columna = Dimension | Magnitud;

export const esDimension = (c: string): c is Dimension => (DIMENSIONES as readonly string[]).includes(c);

/** ¿Pasa la fila los filtros? Con `salvo`, todos menos el de esa columna: es lo que cuenta su reparto. */
export function pasa(fila: Fila, filtros: Filtros, salvo?: Columna): boolean {
  for (const d of DIMENSIONES) {
    if (d === salvo) continue;
    const { si, no } = filtros.cortes[d];
    if (si.length && !fila.valores[d].some((v) => si.includes(v))) return false;
    if (no.length && fila.valores[d].some((v) => no.includes(v))) return false;
  }
  for (const m of MAGNITUDES) {
    if (m === salvo) continue;
    const [desde, hasta] = filtros.tramos[m];
    if (desde == null && hasta == null) continue;
    const v = fila.medidas[m];
    if (v == null) {
      if (m === "importe" && filtros.conSinImporte) continue;
      return false;
    }
    if ((desde != null && v < desde) || (hasta != null && v > hasta)) return false;
  }
  return true;
}

// ── Cambiar un filtro ────────────────────────────────────────────────────

export function conCorte(filtros: Filtros, d: Dimension, corte: Corte): Filtros {
  return { ...filtros, cortes: { ...filtros.cortes, [d]: corte } };
}

export function conTramo(filtros: Filtros, m: Magnitud, tramo: Tramo): Filtros {
  const vacio = tramo[0] == null && tramo[1] == null;
  return {
    ...filtros,
    tramos: { ...filtros.tramos, [m]: tramo },
    conSinImporte: m === "importe" && vacio ? false : filtros.conSinImporte,
  };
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
  if (gesto === "solo") return conCorte(filtros, d, { si: [valor], no: sinEl(no) });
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

export function filtrada(filtros: Filtros, columna: Columna): boolean {
  if (esDimension(columna)) {
    const { si, no } = filtros.cortes[columna];
    return si.length + no.length > 0;
  }
  return filtros.tramos[columna].some((v) => v != null);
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

// ── La URL ───────────────────────────────────────────────────────────────

/**
 * Los que ya existían (`tecnologia`, `ccaa`, `importe_min`, `fecha_desde`…) son los
 * del ámbito global: el filtro sigue puesto al ir al Radar o al Mercado, y los
 * enlaces que ya traían aquí siguen valiendo. Los demás son de esta pantalla.
 */
const PARAM_TRAMO: Record<Magnitud, readonly [string, string]> = {
  importe: ["importe_min", "importe_max"],
  cierre: ["cierre_desde", "cierre_hasta"],
  score: ["score_min", "score_max"],
  publicacion: ["fecha_desde", "fecha_hasta"],
};
const paramFuera = (d: Dimension) => `sin_${d}`;
/** Un órgano lleva comas en el nombre («Correos y Telégrafos, S.A.»). */
const separador = (d: Dimension) => (d === "organo" ? "|" : ",");
/** Columnas en las que se eligió «sin dato»: va aparte porque el resto de la consola lee `ccaa` tal cual. */
const PARAM_VACIOS = "vacios";
const PARAM_SIN_IMPORTE = "sin_importe";
/** El tope de `q` en la API: con uno más, la búsqueda entera se rechaza. */
export const MAX_TEXTO = 200;

export const PARAMETROS_FILTROS: readonly string[] = [
  "q",
  "etiqueta",
  ...DIMENSIONES.flatMap((d) => [d, paramFuera(d)]),
  ...MAGNITUDES.flatMap((m) => PARAM_TRAMO[m]),
  PARAM_VACIOS,
  PARAM_SIN_IMPORTE,
];

const esDia = (m: Magnitud) => m === "cierre" || m === "publicacion";

function leerMedida(m: Magnitud, texto: string | null | undefined): number | null {
  return esDia(m) ? diaNumero(texto) : importeDeUrl(texto);
}

/** De la URL a los filtros. Lo que no se entiende se ignora, como en el resto del ámbito. */
export function leerFiltros(leer: (param: string) => string | null | undefined): Filtros {
  const lista = (param: string, sep: string) => [...new Set((leer(param) ?? "").split(sep).filter(Boolean))];
  const vacios = lista(PARAM_VACIOS, ",");
  const cortes = Object.fromEntries(
    DIMENSIONES.map((d): [Dimension, Corte] => {
      const no = lista(paramFuera(d), separador(d));
      const si = [...lista(d, separador(d)), ...(vacios.includes(d) ? [SIN_DATO] : [])];
      return [d, si.length || no.length ? { si, no } : NADA];
    }),
  ) as Record<Dimension, Corte>;
  const tramos = Object.fromEntries(
    MAGNITUDES.map((m): [Magnitud, Tramo] => {
      const [a, b] = PARAM_TRAMO[m];
      return [m, [leerMedida(m, leer(a)), leerMedida(m, leer(b))]];
    }),
  ) as Record<Magnitud, Tramo>;
  const etiqueta = leer("etiqueta") ?? "";
  return {
    q: (leer("q") ?? "").slice(0, MAX_TEXTO),
    etiqueta: /^\d+$/.test(etiqueta) ? etiqueta : "",
    cortes,
    tramos,
    conSinImporte: leer(PARAM_SIN_IMPORTE) === "1",
  };
}

/** De los filtros a la URL: todos los parámetros, con `null` en los que se quitan. */
export function escribirFiltros(filtros: Filtros): Record<string, string | null> {
  const params: Record<string, string | null> = { q: filtros.q || null, etiqueta: filtros.etiqueta || null };
  for (const d of DIMENSIONES) {
    const { si, no } = filtros.cortes[d];
    params[d] = si.filter((v) => v !== SIN_DATO).join(separador(d)) || null;
    params[paramFuera(d)] = no.join(separador(d)) || null;
  }
  for (const m of MAGNITUDES) {
    PARAM_TRAMO[m].forEach((param, i) => {
      const v = filtros.tramos[m][i];
      params[param] = v == null ? null : esDia(m) ? diaDeNumero(v) : String(v);
    });
  }
  params[PARAM_VACIOS] = DIMENSIONES.filter((d) => filtros.cortes[d].si.includes(SIN_DATO)).join(",") || null;
  params[PARAM_SIN_IMPORTE] = filtros.conSinImporte ? "1" : null;
  return params;
}
