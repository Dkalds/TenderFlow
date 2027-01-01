/** El filtro dicho en palabras: los trozos que se pulsan en el titular. Funciones puras, sin React. */
import { formatCompactCurrency, formatCurrency, formatDia } from "@/lib/utils";
import {
  diaDeNumero,
  filtrada,
  SIN_DATO,
  type Columna,
  type Dimension,
  type Filtros,
  type Magnitud,
  type Puesto,
  type Tramo,
} from "./filtros";
import type { AgruparPor, ColumnaTabla, RotuloValor } from "./orden";

/** Nombre de cada columna en los menús y en el titular de la tabla. */
export const NOMBRE_COLUMNA: Readonly<Record<ColumnaTabla, string>> = {
  titulo: "Licitación",
  tecnologia: "Tecnología",
  ccaa: "Comunidad",
  organo: "Órgano",
  importe: "Importe",
  cierre: "Cierre",
  score: "Score",
  tipo: "Tipo de contrato",
  procedimiento: "Procedimiento",
  estado: "Estado",
  provincia: "Provincia",
  publicacion: "Publicación",
};

/** Y el de cada forma de agrupar: por cierre, los grupos son semanas. */
export const NOMBRE_GRUPO: Readonly<Record<AgruparPor, string>> = { ...NOMBRE_COLUMNA, cierre: "Semana de cierre" };

/** Cómo se llama lo que no trae el dato, en minúscula para que quepa en una frase. */
export const NOMBRE_SIN_DATO: Readonly<Record<Dimension, string>> = {
  tecnologia: "sin tecnología identificada",
  ccaa: "sin comunidad",
  organo: "sin órgano",
  tipo: "sin tipo de contrato",
  procedimiento: "sin procedimiento",
  estado: "sin estado",
  provincia: "sin provincia",
};

export interface Trozo extends Puesto {
  /** Lo que lo une a la frase: «de», «en», «que cierran». */
  union: string;
  texto: string;
}

/** `[dentro, fuera, conjunción de lo de fuera]`. */
const UNION: Readonly<Record<Dimension, readonly [string, string, "y" | "ni"]>> = {
  tipo: ["de", "que no sean de", "ni"],
  tecnologia: ["de", "sin", "ni"],
  ccaa: ["en", "fuera de", "y"],
  provincia: ["en", "fuera de", "y"],
  organo: ["de", "que no sean de", "ni"],
  procedimiento: ["por procedimiento", "que no vayan por", "ni"],
  estado: ["en estado", "que no estén en", "ni"],
};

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
  return redondo ? formatCompactCurrency(importe) : formatCurrency(importe);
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

/** Un tramo en palabras: «100 mil € o más», «del 4 ene al 10 ene», «50 o más». */
export function tramoEnPalabras(m: Magnitud, tramo: Tramo, hoy: number): string {
  const [desde, hasta] = tramo;
  if (desde == null && hasta == null) return "sin acotar";
  // Aquí nada cierra antes de hoy: «hasta hoy» es hoy.
  if (m === "cierre") return hasta === hoy ? "hoy" : rango(tramo, hoy);
  if (m === "publicacion") {
    // Nada se publica mañana: con un «desde», llegar hasta hoy es no tener tope.
    const tope = desde != null && hasta != null && hasta >= hoy ? null : hasta;
    return desde === hoy && tope == null ? "hoy" : rango([desde, tope], hoy);
  }
  if (m === "score") {
    if (hasta == null) return `${desde} o más`;
    return desde == null ? `hasta ${hasta}` : `${desde} a ${hasta}`;
  }
  if (hasta == null) return `${euros(desde!)} o más`;
  // Lo que deja el reparto al arrastrar acaba en ,99: el siguiente ya no entra.
  const sinIncluir = hasta % 1 !== 0;
  const tope = euros(sinIncluir ? Math.ceil(hasta) : hasta);
  if (desde == null) return `${sinIncluir ? "menos de" : "hasta"} ${tope}`;
  return `entre ${euros(desde)} y ${tope}`;
}

const UNION_TRAMO: Readonly<Record<Magnitud, string>> = {
  importe: "de",
  cierre: "que cierran",
  score: "con Score de",
  publicacion: "publicadas",
};

/** El orden en que se leen, que no es el de las columnas. */
const LECTURA: readonly Columna[] = [
  "tipo",
  "tecnologia",
  "importe",
  "ccaa",
  "provincia",
  "organo",
  "procedimiento",
  "estado",
  "publicacion",
  "cierre",
  "score",
];

const esMagnitud = (c: Columna): c is Magnitud => c in UNION_TRAMO;

/** Un trozo suelto, sin la frase que lo explica: «Score 50 o más», «sin Cataluña». */
export const enCorto = ({ de, fuera, union, texto }: Trozo): string => {
  if (de === "q" || de === "etiqueta") return texto;
  return `${esMagnitud(de) ? NOMBRE_COLUMNA[de] : fuera ? union : ""} ${texto}`.trim();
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

export function trozos(
  filtros: Filtros,
  rotulo: RotuloValor,
  hoy: number,
  comunidadDe: ReadonlyMap<string, string> = NINGUNA,
): Trozo[] {
  const frase: Trozo[] = [];
  for (const de of LECTURA) {
    if (!filtrada(filtros, de)) continue;
    if (esMagnitud(de)) {
      frase.push({ de, union: UNION_TRAMO[de], texto: tramoEnPalabras(de, filtros.tramos[de], hoy) });
      continue;
    }
    const [en, fuera, enlace] = UNION[de];
    const { si, no } = filtros.cortes[de];
    if (si.length) {
      const conDato = si.filter((v) => v !== SIN_DATO);
      const nombrar = (valores: readonly string[]) =>
        enumerar(
          valores.map((v) => (v === SIN_DATO ? NOMBRE_SIN_DATO[de] : rotulo(de, v))),
          "o",
        );
      const conComunidad = de === "provincia" && conDato.length > 0 && filtros.cortes.ccaa.si.length > 0;
      frase.push({
        de,
        ...(conComunidad
          ? juntoAComunidades(filtros.cortes, nombrar, comunidadDe, rotulo)
          : {
              union: conDato.length ? en : "",
              texto: nombrar(si.includes(SIN_DATO) ? [...conDato, SIN_DATO] : conDato),
            }),
      });
    }
    if (no.length === 1 && no[0] === SIN_DATO) {
      // Quitar lo que no trae el dato es quedarse con lo que sí: «con tecnología identificada».
      frase.push({ de, fuera: true, union: "", texto: NOMBRE_SIN_DATO[de].replace(/^sin/, "con") });
    } else if (no.length) {
      const nombres = no.map((v) => (v === SIN_DATO ? `«${NOMBRE_SIN_DATO[de]}»` : rotulo(de, v)));
      frase.push({ de, fuera: true, union: fuera, texto: enumerar(nombres, enlace) });
    }
  }
  // Detrás del sustantivo y antes de los plazos se entendería peor: el texto va al final.
  if (filtros.q) frase.push({ de: "q", union: "que hablan de", texto: `«${filtros.q}»` });
  if (filtros.etiqueta) frase.push({ de: "etiqueta", union: "con tu etiqueta", texto: filtros.etiqueta });
  return frase;
}
