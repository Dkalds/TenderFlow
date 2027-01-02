/** El filtro dicho en palabras: los trozos que se pulsan en el titular. Funciones puras, sin React. */
import type { Plazo } from "@/lib/plazo-licitaciones";
import { formatCompactCurrency, formatCurrency, formatDia, formatNumber } from "@/lib/utils";
import {
  COLUMNAS,
  DIMENSION,
  ENTRADA,
  ladoVacio,
  MAGNITUD,
  type Columna,
  type Dimension,
  type Magnitud,
} from "./catalogo";
import type { EntradaDimension, Unidad } from "./columna";
import {
  diaDeNumero,
  esDimension,
  filtrada,
  SIN_DATO,
  soloSinDato,
  type Corte,
  type Filtros,
  type Puesto,
  type Tramo,
} from "./filtros";
import type { AgruparPor } from "./grupos";
import type { ColumnaTabla, RotuloValor } from "./orden";

/** Nombre de cada columna en los menús y en el titular de la tabla. */
export const NOMBRE_COLUMNA = {
  titulo: "Licitación",
  ...Object.fromEntries(COLUMNAS.map((c) => [c, ENTRADA[c].nombre])),
} as Readonly<Record<ColumnaTabla, string>>;

/** Lo que se enseña, una y varias. */
export const NOMBRE_PLAZO: Readonly<Record<Plazo, readonly [string, string]>> = {
  abiertas: ["licitación abierta", "licitaciones abiertas"],
  cerradas: ["licitación cerrada", "licitaciones cerradas"],
  todas: ["licitación", "licitaciones"],
};
export const TITULO_PLAZO: Readonly<Record<Plazo, string>> = {
  abiertas: "Licitaciones abiertas",
  cerradas: "Licitaciones cerradas",
  todas: "Licitaciones",
};

/** Y el de cada forma de agrupar: por cierre, los grupos son semanas, meses o años. */
export const NOMBRE_GRUPO: Readonly<Record<AgruparPor, string>> = { ...NOMBRE_COLUMNA, cierre: "Fecha de cierre" };

/** Un nombre dentro de una frase: «grupo CPV», pero «ENS» tal cual. */
export const minuscula = (texto: string) => texto.replace(/^\p{Lu}(?=\p{Ll})/u, (letra) => letra.toLowerCase());

/** El de una columna: «Score» se escribe siempre así. */
export const enFrase = (columna: ColumnaTabla): string =>
  columna === "score" ? NOMBRE_COLUMNA.score : minuscula(NOMBRE_COLUMNA[columna]);

export interface Trozo extends Puesto {
  /** Lo que lo une a la frase: «de», «en», «que cierran». */
  union: string;
  texto: string;
}

/** Lo que mide un texto a 20 px de letra, tirando por lo alto: hace falta antes de pintarlo. */
const medida = (texto: string) =>
  [...texto].reduce((suma, c) => suma + (/[mw]/i.test(c) ? 21 : c === c.toLowerCase() ? 11 : 16), 0);
/** Los huecos y la «×» de un trozo. */
const ADORNOS = 42;
/** «y 12 más», detrás de los que caben. */
const RESTO = 72;

/**
 * Cuántos trozos caben en dos líneas de `ancho` píxeles detrás de `inicio`: cada uno salta de
 * línea entero, y si no cabe en una se recorta. Uno cabe siempre.
 */
export function trozosQueCaben(lista: readonly Trozo[], inicio: string, ancho: number): number {
  let linea = 1;
  let libre = ancho - medida(inicio);
  const sobra = lista.findIndex(({ union, texto }, i) => {
    const suyo = Math.min(medida(union + texto) + ADORNOS, ancho - RESTO);
    if (suyo > libre) {
      linea++;
      libre = ancho;
    }
    libre -= suyo;
    return linea > 2 || (linea === 2 && libre < RESTO && i < lista.length - 1);
  });
  return sobra < 0 ? lista.length : sobra;
}

/** `Intl` pone «u» y «e» donde tocan: «Salesforce u Oracle». */
const LISTAS = {
  o: new Intl.ListFormat("es", { type: "disjunction" }),
  y: new Intl.ListFormat("es", { type: "conjunction" }),
};

function enumerar(valores: readonly string[], union: "o" | "y" | "ni"): string {
  const caben = valores.length > 3 ? [...valores.slice(0, 2), `${valores.length - 2} más`] : valores;
  if (union !== "ni") return LISTAS[union].format(caben);
  return caben.length < 2 ? (caben[0] ?? "") : `${caben.slice(0, -1).join(", ")} ni ${caben.at(-1)}`;
}

/** «100 mil €» si es redondo; si no, entero: redondear un filtro diría otra cosa. */
export function euros(importe: number): string {
  const redondo = importe >= 1e6 ? importe % 1e5 === 0 : importe >= 1e4 && importe % 1e3 === 0;
  if (!Number.isInteger(importe)) return `${formatNumber(importe)} €`;
  return redondo ? formatCompactCurrency(importe) : formatCurrency(importe);
}

/** `[singular, plural]` de lo que se cuenta. */
const UNIDADES: Readonly<Record<Exclude<Unidad, "dia" | "euros">, readonly [string, string]>> = {
  puntos: ["", ""],
  pct: ["%", "%"],
  meses: [" mes", " meses"],
  lotes: [" lote", " lotes"],
  ofertas: [" oferta", " ofertas"],
  esperadas: [" oferta esperada", " ofertas esperadas"],
};

/** Una cifra con su unidad: «12 meses», «7,5%», «100 mil €». Tal cual: redondear un filtro diría otra cosa. */
export function cifra(valor: number, unidad: Exclude<Unidad, "dia">): string {
  return unidad === "euros" ? euros(valor) : `${formatNumber(valor)}${UNIDADES[unidad][valor === 1 ? 0 : 1]}`;
}

/** «15 ene», y con el año si está a casi un año de hoy. */
export function rotuloDia(dia: number, hoy: number): string {
  const iso = diaDeNumero(dia);
  const texto = formatDia(iso, { day: "numeric", month: "short" });
  return Math.abs(dia - hoy) > 300 ? `${texto} ${iso.slice(0, 4)}` : texto;
}

function rango([desde, hasta]: Tramo, hoy: number): string {
  if (desde == null) return `hasta el ${rotuloDia(hasta!, hoy)}`;
  if (hasta == null) return `desde el ${rotuloDia(desde, hoy)}`;
  if (desde === hasta) return `el ${rotuloDia(desde, hoy)}`;
  return `del ${rotuloDia(desde, hoy)} al ${rotuloDia(hasta, hoy)}`;
}

const SIN_LOTES = "sin lotes";

/** Un tramo en palabras: «100 mil € o más», «del 4 ene al 10 ene», «entre 6 y 12 meses». */
export function tramoEnPalabras(m: Magnitud, tramo: Tramo, hoy: number, plazo: Plazo = "abiertas"): string {
  const [desde, hasta] = tramo;
  const { unidad } = MAGNITUD[m];
  if (desde == null && hasta == null) return "sin acotar";
  if (unidad === "dia") {
    const nada = ladoVacio(m, plazo);
    // Ninguna abierta cierra antes de hoy: «hasta hoy» es hoy.
    if (nada === "antes de hoy" && hasta === hoy) return "hoy";
    // Nada se publica mañana: con un «desde», llegar hasta hoy es no tener tope.
    const sinTope = nada === "después de hoy" && desde != null && hasta != null && hasta >= hoy;
    const tope = sinTope ? null : hasta;
    return nada === "después de hoy" && desde === hoy && tope == null ? "hoy" : rango([desde, tope], hoy);
  }
  // «Más de 2 años» empieza en 24,01.
  const sinEl = desde != null && Math.round(desde * 100) % 100 === 1;
  const suelo = sinEl ? Math.floor(desde) : desde;
  // Más del 100% no hay.
  if (hasta == null) {
    if (unidad === "pct" && suelo! >= 100) return "100%";
    return sinEl ? `más de ${cifra(suelo!, unidad)}` : `${cifra(suelo!, unidad)} o más`;
  }
  // Lo que deja el reparto al arrastrar acaba en ,99: el siguiente ya no entra.
  const sinIncluir = Math.round(hasta * 100) % 100 === 99;
  const tope = cifra(sinIncluir ? Math.ceil(hasta) : hasta, unidad);
  if (desde == null) {
    if (unidad === "lotes" && hasta === 0) return SIN_LOTES;
    return `${sinIncluir ? "menos de" : "hasta"} ${tope}`;
  }
  if (unidad === "puntos") return `${desde} a ${hasta}`;
  if (desde === hasta) return tope;
  const primero = unidad === "euros" ? euros(suelo!) : formatNumber(suelo!);
  return `entre ${sinEl ? "más de " : ""}${primero} y ${sinIncluir ? "menos de " : ""}${tope}`;
}

/** La unión cuando solo queda una: «que cierra», «que no es», «publicada». */
export const enSingular = (union: string): string =>
  union
    .replace(/^(que(?: no)?) son\b/, "$1 es")
    .replace(/^(que(?: no)? \p{L}+)n(?=\s|$)/u, "$1")
    .replace(/^(publicada|llegada|adjudicada)s/, "$1");

/** Las cuentas que se dicen con lo que cuentan: «2 lotes o más». */
const SE_EXPLICAN: readonly Unidad[] = ["lotes", "ofertas", "esperadas"];

/** Un trozo suelto, sin la frase que lo explica: «Score 50 o más», «sin Cataluña», «con los pliegos leídos». */
export const enCorto = ({ de, fuera, union, texto }: Trozo): string => {
  if (de === "q" || de === "etiqueta") return texto;
  // Sin unión se entiende solo: «sin dato de importe».
  if (!esDimension(de)) {
    return !union || SE_EXPLICAN.includes(MAGNITUD[de].unidad) ? texto : `${NOMBRE_COLUMNA[de]} ${texto}`;
  }
  // «Cataluña» ya dice de qué habla; «leídos», no.
  return `${fuera || !DIMENSION[de].seEscribe ? union : ""} ${texto}`.trim();
};

export const quitarEnPalabras = ({ de, union, texto }: Trozo): string =>
  de === "q" ? `Quitar el texto ${texto}` : `Quitar «${`${union} ${texto}`.trim()}»`;

const NINGUNA: ReadonlyMap<string, string> = new Map();

/**
 * Las provincias se suman a las comunidades elegidas, salvo las de una de ellas, que la acotan (`pasa`):
 * «en Madrid o Cataluña, de Cataluña solo en Barcelona, o en Huesca». Lo que no dice su provincia, detrás.
 */
function juntoAComunidades(
  { ccaa, provincia }: Filtros["cortes"],
  nombrar: (valores: readonly string[]) => string,
  comunidadDe: typeof NINGUNA,
  rotulo: RotuloValor,
): Pick<Trozo, "union" | "texto"> {
  const sinDato = provincia.si.filter((p) => p === SIN_DATO);
  const suma = (p: string) => !ccaa.si.includes(comunidadDe.get(p) ?? "");
  const acotan = provincia.si.filter((p) => p !== SIN_DATO && !suma(p));
  const suman = provincia.si.filter((p) => p !== SIN_DATO && suma(p));
  if (!acotan.length) return { union: "o en", texto: nombrar([...suman, ...sinDato]) };
  const acotadas = [...new Set(acotan.map((p) => comunidadDe.get(p)!))];
  const cuales = acotadas.map((c) => rotulo("ccaa", c));
  return {
    union: acotadas.length === ccaa.si.length ? "solo en" : `de ${enumerar(cuales, "y")} solo en`,
    texto: suman.length
      ? `${nombrar(acotan)}, o en ${nombrar([...suman, ...sinDato])}`
      : nombrar([...acotan, ...sinDato]),
  };
}

/** Lo que se dice sin la unión de su columna: «sin comunidad». */
const suelto = ({ sinDato, sueltos }: EntradaDimension, valor: string): string | undefined =>
  valor === SIN_DATO ? sinDato : sueltos?.[valor]?.[0];

/** Y lo que queda al excluir solo eso: «con comunidad». */
function queda({ sinDato, sueltos }: EntradaDimension, { si, no }: Corte): string | undefined {
  const [valor, ...mas] = no.filter((v) => v !== SIN_DATO);
  if (mas.length) return undefined;
  if (valor == null) return sinDato.replace(/^sin/, "con");
  const con = si.includes(SIN_DATO) ? undefined : sueltos?.[valor]?.[1];
  // Sin las que dicen que no piden ninguna siguen estando las que no lo dicen, salvo que se hayan elegido otras.
  return con && (si.length || no.includes(SIN_DATO) ? con : `${con}, o ${sinDato}`);
}

function trozosDeValores(
  de: Dimension,
  { cortes }: Filtros,
  rotulo: RotuloValor,
  comunidadDe: typeof NINGUNA,
): Trozo[] {
  const entrada = DIMENSION[de];
  const [en, fuera, enlace] = entrada.union;
  const { si, no } = cortes[de];
  const decir = (v: string) => (entrada.enteros ? v : entrada.comunes ? minuscula(rotulo(de, v)) : rotulo(de, v));
  const nombrar = (valores: readonly string[]) =>
    enumerar(
      valores.map((v) => suelto(entrada, v) ?? decir(v)),
      "o",
    );
  const frase: Trozo[] = [];
  const conUnion = si.filter((v) => !suelto(entrada, v));
  if (si.length && de === "provincia" && conUnion.length && cortes.ccaa.si.length) {
    frase.push({ de, ...juntoAComunidades(cortes, nombrar, comunidadDe, rotulo) });
  } else if (si.length) {
    // Lo que va sin la unión, detrás: «de SAP o sin tecnología identificada».
    const sueltos = si.filter((v) => suelto(entrada, v));
    frase.push({ de, union: conUnion.length ? en : "", texto: nombrar([...conUnion, ...sueltos]) });
  }
  if (no.length) {
    const conDato = no.every((v) => v === SIN_DATO) ? entrada.conDato : undefined;
    const resto = conDato ?? queda(entrada, cortes[de]);
    const nombres = no.map((v) => {
      const dicho = suelto(entrada, v);
      return dicho ? `«${dicho}»` : decir(v);
    });
    const union = conDato ? en : resto ? "" : fuera;
    frase.push({ de, fuera: true, union, texto: resto ?? enumerar(nombres, enlace) });
  }
  return frase;
}

export function trozos(
  filtros: Filtros,
  rotulo: RotuloValor,
  hoy: number,
  comunidadDe: ReadonlyMap<string, string> = NINGUNA,
  plazo: Plazo = "abiertas",
): Trozo[] {
  const frase = COLUMNAS.filter((de) => filtrada(filtros, de)).flatMap((de: Columna): Trozo[] => {
    if (esDimension(de)) return trozosDeValores(de, filtros, rotulo, comunidadDe);
    if (soloSinDato(filtros, de)) return [{ de, union: "", texto: `sin dato de ${enFrase(de)}` }];
    const { vacio, union, unionConCerradas = union } = MAGNITUD[de];
    const tramo = tramoEnPalabras(de, filtros.tramos[de], hoy, plazo);
    const texto = filtros.conSinDato.includes(de) ? `${tramo}, o ${minuscula(vacio)}` : tramo;
    return [{ de, union: tramo === SIN_LOTES ? "" : plazo === "abiertas" ? union : unionConCerradas, texto }];
  });
  // Detrás del sustantivo y antes de los plazos se entendería peor: el texto va al final.
  if (filtros.q) frase.push({ de: "q", union: "que hablan de", texto: `«${filtros.q}»` });
  if (filtros.etiqueta) frase.push({ de: "etiqueta", union: "con tu etiqueta", texto: filtros.etiqueta });
  return frase;
}
