/** Cómo se dicen las cifras de Mercado. Funciones puras: la pantalla solo las pinta. */
import type { Schemas } from "@/lib/api-types";
import { EMPTY, formatCompactCurrency, formatDia, formatNumber, MESES_LARGOS } from "@/lib/utils";

export type Mercado = Schemas["MercadoResult"];
export type Ambito = Schemas["AmbitoMercado"];
export type Comunidad = Schemas["ComunidadMercado"];

/** Con menos al año, la API no da medias. */
export const POCAS = 20;
/** Con menos, un porcentaje de cambio exagera: se dice cuántas eran. */
const MINIMO_CAMBIO = 50;

const NB = "\u00a0";

export const mil = (n: number): string => formatNumber(n, "es-ES", { agruparSiempre: true });
export const pct = (n: number): string => `${formatNumber(Math.round(n * 10) / 10)}${NB}%`;
export const pctEntero = (n: number): string => `${formatNumber(Math.round(n))}${NB}%`;

export function euros(importe: number | null | undefined): string {
  if (importe == null) return EMPTY;
  return importe < 1e6 ? `${mil(Math.round(importe))}${NB}€` : formatCompactCurrency(importe);
}

export const suma = (valores: readonly number[]): number => valores.reduce((a, b) => a + b, 0);
export function licitaciones(n: number): string {
  if (n === 0) return "Ninguna licitación";
  return n === 1 ? "Una licitación" : `${mil(n)} licitaciones`;
}
export const mesLargo = (mes: string): string => MESES_LARGOS[Number(mes.slice(5)) - 1] ?? mes;
export const diaLargo = (dia: string): string => formatDia(dia, { day: "numeric", month: "long" });

/** Los nombres que no caben en un titular ni en una columna estrecha. */
const CORTOS: Readonly<Record<string, string>> = {
  MICROSOFT: "Microsoft",
  ERP: "ERP genérico",
  CRM: "CRM genérico",
  CLOUD_INFRA: "Infraestructura y cloud",
  PUESTO_TRABAJO: "Puesto de trabajo",
  GIS: "GIS",
};

/** De «Servicios TI: consultoría, desarrollo de software…», lo de antes de los dos puntos. */
export const corto = ({ codigo, nombre }: Pick<Ambito, "codigo" | "nombre">): string =>
  CORTOS[codigo] ?? nombre.split(":")[0];

/** El nombre dentro de una frase: en minúscula, salvo las marcas y las siglas. */
export function enFrase(ambito: Pick<Ambito, "codigo" | "nombre" | "grupo">): string {
  if (ambito.grupo === "todo") return "tecnología";
  const nombre = corto(ambito);
  const propio = ambito.grupo === "fabricante" || /^\p{Lu}{2}/u.test(nombre);
  return propio ? nombre : nombre.charAt(0).toLowerCase() + nombre.slice(1);
}

/** Cuánto cambia, en % entero. */
export const variacion = (anterior: number, actual: number): number =>
  Math.round((100 * (actual - anterior)) / anterior);
export const comparable = ({ anterior, actual }: Pick<Ambito, "anterior" | "actual">): boolean =>
  anterior >= MINIMO_CAMBIO && actual >= MINIMO_CAMBIO;

/** El cambio en una celda: «+5 %», o «eran 33» si son tan pocas que el porcentaje engaña. */
export function cambio({ anterior, actual }: Pick<Ambito, "anterior" | "actual">): string {
  if (!comparable({ anterior, actual })) {
    return anterior === 0 ? "no había" : `${anterior === 1 ? "era" : "eran"} ${mil(anterior)}`;
  }
  const v = variacion(anterior, actual);
  return v === 0 ? "igual" : `${v > 0 ? "+" : "−"}${Math.abs(v)}${NB}%`;
}

/** El mismo cambio, en una frase que sigue a «N licitaciones en un año». */
export function fraseCambio({ anterior, actual }: Pick<Ambito, "anterior" | "actual">): string {
  if (!comparable({ anterior, actual })) {
    if (anterior === 0) return "El anterior no hubo ninguna.";
    if (anterior === actual) return anterior === 1 ? "El anterior, otra." : "Las mismas que el anterior.";
    return anterior === 1 ? "El anterior fue una." : `El anterior fueron ${mil(anterior)}.`;
  }
  const v = variacion(anterior, actual);
  if (Math.abs(v) <= 1) return "Casi las mismas que el anterior.";
  return `Un ${Math.abs(v)}${NB}% ${v > 0 ? "más" : "menos"} que el anterior.`;
}

/** Lo que baja el precio: la mediana, «nada» si no llega a media décima. */
export const baja = (v: number | null | undefined): string => (v == null ? EMPTY : v < 0.05 ? "nada" : pct(v));

/** Los filtros de Licitaciones que dejan justo lo que se está mirando. */
export function filtrosDe(ambito: Pick<Ambito, "codigo" | "grupo">, ccaa?: string): Record<string, string> {
  return {
    ...(ambito.grupo === "todo" ? { sin_tecnologia: "-" } : { tecnologia: ambito.codigo }),
    ...(ccaa && { ccaa }),
  };
}

export const verEnPlazo = (n: number): string => (n === 1 ? "Ver la que está en plazo" : `Ver las ${mil(n)} en plazo`);

/** De qué fechas y de qué plataformas son las cifras, y qué les falta. */
export function procedencia(mercado: Pick<Mercado, "desde" | "hasta">, ambito: Ambito): string {
  const anio = (dia: string) => ` de ${dia.slice(0, 4)}`;
  const mismo = mercado.desde.slice(0, 4) === mercado.hasta.slice(0, 4);
  const falta = [
    ambito.actual >= POCAS && ambito.sin_importe > 0 && ([ambito.sin_importe, "presupuesto sin IVA"] as const),
    ambito.sin_comunidad > 0 && ambito.grupo !== "cpv" && ([ambito.sin_comunidad, "comunidad"] as const),
  ]
    .filter((x) => x !== false)
    .map(([n, que], i) => (n === 1 ? `${i ? "una" : "Una"} no dice su ${que}` : `${mil(n)} no dicen su ${que}`))
    .join(" y ");
  return (
    `Del ${diaLargo(mercado.desde)}${mismo ? "" : anio(mercado.desde)} al ${diaLargo(mercado.hasta)}${anio(mercado.hasta)}, ` +
    "en las plataformas de contratación del Estado y de Cataluña, las dos completas en ambos años." +
    (falta && ` ${falta}.`)
  );
}
