/**
 * El borrador de las líneas de coste (CU-44): lo que hay en los campos, que son
 * cadenas, y su paso al cuerpo de la API.
 *
 * Aquí no se suma nada: los importes y el margen son de la API.
 */
import type { Schemas } from "@/lib/api-types";

type LineaIn = Schemas["LineaCosteIn"];
type LineaOut = Schemas["LineaCosteOut"];
export type SugerenciaCoste = Schemas["SugerenciaCoste"];
export type CategoriaCoste = LineaOut["categoria"];

export const CATEGORIAS: Record<CategoriaCoste, string> = {
  personal: "Personal",
  subcontratacion: "Subcontratación",
  licencias: "Licencias",
  otros: "Otros",
  indirectos: "Indirectos",
};

export interface FilaCoste {
  /** Clave de React; no viaja. */
  id: string;
  /** Un porcentaje sobre las directas, o una cantidad por su coste unitario. */
  forma: "importe" | "porcentaje";
  categoria: CategoriaCoste;
  concepto: string;
  cantidad: string;
  coste: string;
  porcentaje: string;
  /** Lo que sumaba al guardarla; `null` en una línea nueva o cambiada. */
  importe: number | null;
}

export type CampoFila = "concepto" | "cantidad" | "coste" | "porcentaje";
export type ErroresFila = Partial<Record<CampoFila, string>>;

const texto = (n: number | null | undefined) => (n == null ? "" : String(n).replace(".", ","));

export function filasDe(lineas: readonly LineaOut[]): FilaCoste[] {
  return lineas.map((linea, i) => ({
    id: `guardada-${i}`,
    forma: linea.porcentaje != null ? "porcentaje" : "importe",
    categoria: linea.categoria,
    concepto: linea.concepto,
    cantidad: texto(linea.cantidad),
    coste: texto(linea.coste_unitario_eur),
    porcentaje: texto(linea.porcentaje),
    importe: linea.importe_eur,
  }));
}

let siguiente = 0;

export function filaNueva(cambios: Partial<FilaCoste> = {}): FilaCoste {
  siguiente += 1;
  return {
    id: `nueva-${siguiente}`,
    forma: "importe",
    categoria: "personal",
    concepto: "",
    cantidad: "",
    coste: "",
    porcentaje: "",
    importe: null,
    ...cambios,
  };
}

/**
 * La línea de un perfil del pliego, **sin coste**: la tarifa máxima es un
 * precio de venta y rellenarla como coste daría un margen falso.
 */
export function filaDeSugerencia(sugerencia: SugerenciaCoste): FilaCoste {
  return filaNueva({ concepto: conceptoDe(sugerencia), cantidad: texto(sugerencia.horas) });
}

export function conceptoDe(sugerencia: SugerenciaCoste): string {
  return sugerencia.horas != null ? `${sugerencia.concepto} (horas)` : sugerencia.concepto;
}

/**
 * Una cifra con coma o punto decimal, o `null`. «1.500» se rechaza en vez de
 * leerse como uno y medio: en un coste, ese error no se ve hasta que se pierde
 * dinero.
 */
export function cifra(valor: string, decimales: number): number | null {
  const limpio = valor.trim();
  if (!new RegExp(`^\\d{1,12}([.,]\\d{1,${decimales}})?$`).test(limpio)) return null;
  if (/^\d{1,3}\.\d{3}$/.test(limpio)) return null;
  return Number(limpio.replace(",", "."));
}

const SIN_MILES = "Solo cifras, sin puntos de miles y con dos decimales como mucho.";

export function erroresDe(fila: FilaCoste): ErroresFila {
  const errores: ErroresFila = {};
  if (!fila.concepto.trim()) errores.concepto = "Ponle nombre a la línea.";
  if (fila.forma === "porcentaje") {
    const porcentaje = cifra(fila.porcentaje, 3);
    if (porcentaje == null || porcentaje > 999) errores.porcentaje = "Escribe un porcentaje, como 13 o 13,5.";
    return errores;
  }
  if (!fila.cantidad.trim()) errores.cantidad = "Falta la cantidad.";
  else if (cifra(fila.cantidad, 2) == null) errores.cantidad = SIN_MILES;
  if (!fila.coste.trim()) errores.coste = "Falta el coste.";
  else if (cifra(fila.coste, 2) == null) errores.coste = SIN_MILES;
  return errores;
}

/** Solo con las filas ya validadas por `erroresDe`. */
export function cuerpoDe(filas: readonly FilaCoste[]): LineaIn[] {
  return filas.map((fila) =>
    fila.forma === "porcentaje"
      ? { categoria: "indirectos", concepto: fila.concepto.trim(), porcentaje: cifra(fila.porcentaje, 3) }
      : {
          categoria: fila.categoria,
          concepto: fila.concepto.trim(),
          cantidad: cifra(fila.cantidad, 2),
          coste_unitario_eur: cifra(fila.coste, 2),
        },
  );
}

/** Para saber si hay cambios sin guardar, y si lo guardado cambió por debajo. */
export function huella(filas: readonly FilaCoste[]): string {
  return JSON.stringify(
    filas.map((f) => [f.forma, f.categoria, f.concepto, f.cantidad, f.coste, f.porcentaje]),
  );
}
