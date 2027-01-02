/** De qué consta la entrada de una columna en el catálogo de Licitaciones (`catalogo.ts`) y lo que comparten varias. */
import type { MetaFilters, Schemas } from "@/lib/api-types";
import type { Plazo } from "@/lib/plazo-licitaciones";
import { resolverCodigo, type FamiliaCodigo } from "@/lib/procedimientos";

/** Cómo acabó: solo lo traen las cerradas. */
interface Adjudicacion {
  adjudicatarios: readonly string[] | null;
  importe_adjudicado: number | null;
  baja_real_pct: number | null;
  n_ofertas: number | null;
  pyme: boolean | null;
  fecha_adjudicacion: string | null;
}
export type Licitacion = Schemas["LicitacionEnPlazo"] & Partial<Adjudicacion>;

/** Cómo se juntan las columnas en los menús, en el orden en que se ofrecen. */
export const FAMILIAS = {
  que: "Qué se compra",
  dinero: "Dinero",
  quien: "Quién compra y dónde",
  como: "Cómo se contrata",
  anuncio: "El anuncio",
  plazos: "Plazos",
  adjudicacion: "Adjudicación",
  empresa: "Para tu empresa",
} as const;
export type Familia = keyof typeof FAMILIAS;

/** Lo que da nombre a los códigos y llega de la API. */
export interface Catalogos {
  meta: Pick<MetaFilters, FamiliaCodigo> | undefined;
  /** El nombre de cada grupo de CPV que sale en la lista. */
  gruposCpv: ReadonlyMap<string, string>;
}

interface EntradaComun {
  nombre: string;
  /** El de la cabecera, cuando el entero no cabe en su ancho. */
  corto?: string;
  familia: Familia;
  /** El de la tabla. Por debajo de 1280 px, las columnas de entrada se aprietan para caber. */
  ancho: string;
  /** Lo que su nombre no dice, encima de su filtro. */
  ayuda?: string;
  /** Las demás no lo traen nunca: donde solo están ellas, la columna no se ofrece. */
  solo?: Exclude<Plazo, "todas">;
}

export interface EntradaDimension extends EntradaComun {
  clase: "valores";
  lee: (lic: Licitacion) => string | readonly string[] | null | undefined;
  /** Cómo se llama lo que no trae el dato, en minúscula para que quepa en una frase. */
  sinDato: string;
  /** Lo que sigue a la unión al quitar solo esas, si cambiar «sin» por «con» diría de más. */
  conDato?: string;
  /** Lo que une sus valores a la frase del titular: `[dentro, fuera, conjunción de lo de fuera]`. */
  union: readonly [string, string, "o" | "y" | "ni"];
  /** El nombre de un valor; sin él, el valor tal cual. */
  rotulo?: (valor: string, catalogos: Catalogos) => string;
  /** Sus valores no son nombres propios: en la frase van en minúscula. */
  comunes?: true;
  /** Su nombre corto solo se entiende en su columna: en la frase van enteros. */
  enteros?: true;
  /** Sus valores son cifras: se ordenan de menor a mayor, y no de la A a la Z. */
  cifras?: true;
  /** Valores que se dicen sin la unión: `[al elegirlo, al excluirlo]`. */
  sueltos?: Readonly<Record<string, readonly [string, string]>>;
  /** Nombres largos que empiezan casi todos igual: en las listas ocupan dos líneas. */
  largos?: true;
  /** Lo que separa sus valores en la URL si ellos llevan comas («Correos y Telégrafos, S.A.»). */
  separador?: "|";
  /** El campo de la banda reconoce sus nombres al escribirlos. */
  seEscribe?: true;
}

export type Unidad = "euros" | "dia" | "puntos" | "meses" | "pct" | "lotes" | "ofertas" | "esperadas";

export interface EntradaMagnitud extends EntradaComun {
  clase: "tramo";
  /** La cifra o la fecha, como la da la API. */
  lee: (lic: Licitacion) => number | string | null | undefined;
  /** «2 a 18»: en su celda y en el fichero, en vez de la cifra, cuando suelta diría más de lo que se sabe. */
  intervalo?: (lic: Licitacion) => string | null;
  /** Lo que va en el fichero sin la cifra, cuando dejarlo vacío callaría algo. */
  sinCifra?: (lic: Licitacion) => string | null;
  unidad: Unidad;
  /** Lo que la une a la frase del titular. */
  union: string;
  /** Y si también hay cerradas, cuando esa solo vale para lo que está por venir. */
  unionConCerradas?: string;
  /** Lo que se lee en su celda sin el dato. */
  vacio: string;
  /** El primer clic ordena de más a menos: lo que se busca está arriba del todo. */
  desc?: true;
  /** En una fecha, el lado de hoy en el que no hay ninguna. Antes de hoy, solo entre las abiertas (`ladoVacio`). */
  nada?: "antes de hoy" | "después de hoy";
  /** Los parámetros de la URL, si no son los de su nombre. */
  params?: readonly [string, string];
}

export type EntradaColumna = EntradaDimension | EntradaMagnitud;

export const SIN_IMPORTE = "Sin importe";
export const SIN_FECHA = "Sin fecha";
export const SIN_CIFRA = "Sin dato";

/** Cómo acabó la convocatoria que otra parece repetir. */
export const ETIQUETA_ANTERIOR = {
  desierto: "Desierta",
  desistimiento: "Dejada por desistimiento",
  renuncia: "Dejada por renuncia",
  sin_adjudicar: "Sin adjudicar",
  anulada: "Anulada",
};

/** «Sin importe (2)»: los hay, aunque ninguno publique por cuánto se adjudicó. */
export const cuantosSinImporte = (negocio: Licitacion["negocio_enlazado"]) =>
  negocio ? `${SIN_IMPORTE} (${negocio.contratos})` : null;

/** El nombre de un código CODICE, del catálogo que sirve la API. */
export const deCodice =
  (familia: FamiliaCodigo) =>
  (codigo: string, { meta }: Catalogos): string =>
    resolverCodigo(meta, familia, codigo)?.etiqueta ?? codigo;

/** El nombre de un valor en una tabla; el que no está en ella, tal cual. */
export const deTabla =
  (tabla: Readonly<Record<string, string>>) =>
  (valor: string): string =>
    tabla[valor] ?? valor;
