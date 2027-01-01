/** Ordenar las licitaciones. Agruparlas, en `grupos.ts`. Funciones puras, sin React. */
import type { Plazo } from "@/lib/plazo-licitaciones";
import { formatNumber } from "@/lib/utils";
import { DIMENSION, ENTRADA } from "./catalogo";
import { DE_ENTRADA } from "./entrada";
import { esDimension, SIN_DATO, type Columna, type Dimension, type Fila } from "./filtros";

/** Las columnas de la tabla: las de los filtros y el título. */
export type ColumnaTabla = "titulo" | Columna;

export interface Orden {
  por: ColumnaTabla;
  desc: boolean;
}

/** Hacia dónde ordena el primer clic. De una fecha, entre las abiertas lo que antes llega; si no, lo más reciente. */
export function empiezaDesc(por: ColumnaTabla, plazo: Plazo): boolean {
  const entrada = por === "titulo" ? null : ENTRADA[por];
  return entrada?.clase === "tramo" && (entrada.desc === true || (entrada.unidad === "dia" && plazo !== "abiertas"));
}

/** Los rótulos de cada valor (`SAP`, `Servicios`), que es por lo que se ordena y no por el código. */
export type RotuloValor = (d: Dimension, valor: string) => string;

/**
 * El orden tras pulsar una cabecera: su sentido natural, el contrario y el de entrada. Con
 * `sumar` se añade a los que ya hay en vez de sustituirlos.
 */
export function alPulsar(orden: readonly Orden[], por: ColumnaTabla, sumar: boolean, plazo: Plazo): readonly Orden[] {
  const natural = empiezaDesc(por, plazo);
  const actual = orden.find((o) => o.por === por);
  const otros = sumar ? orden.filter((o) => o.por !== por) : [];
  if (!actual) return [...otros, { por, desc: natural }];
  const siguiente = actual.desc === natural ? [...otros, { por, desc: !natural }] : otros;
  return siguiente.length ? siguiente : DE_ENTRADA[plazo].orden;
}

export function mismoOrden(a: readonly Orden[], b: readonly Orden[]): boolean {
  return escribirOrden(a) === escribirOrden(b);
}

export function escribirOrden(orden: readonly Orden[]): string {
  return orden.map((o) => `${o.por}${o.desc ? ".desc" : ""}`).join(",");
}

/** El orden de la URL, sin las columnas que no existen; vacío si no dice ninguna. */
export function leerOrden(texto: string | null | undefined, columnas: readonly ColumnaTabla[]): readonly Orden[] {
  return (texto ?? "").split(",").flatMap((trozo): Orden[] => {
    const [por, sentido] = trozo.split(".");
    return (columnas as readonly string[]).includes(por)
      ? [{ por: por as ColumnaTabla, desc: sentido === "desc" }]
      : [];
  });
}

export const comparador = new Intl.Collator("es", { sensitivity: "base", numeric: true });

type Clave = string | number | null;

function claveDe(fila: Fila, por: ColumnaTabla, rotulo: RotuloValor): Clave {
  if (por === "titulo") return fila.lic.titulo || null;
  if (!esDimension(por)) return fila.medidas[por];
  const [valor] = fila.valores[por];
  if (valor === SIN_DATO) return null;
  return DIMENSION[por].cifras ? Number(valor) : rotulo(por, valor);
}

/** Cada texto, por su puesto de la A a la Z: se comparan una vez los distintos, y no los de cada par de filas. */
function enCifras(claves: readonly Clave[]): readonly (number | null)[] {
  const textos = [...new Set(claves)].filter((clave) => typeof clave === "string").sort(comparador.compare);
  const puestos = new Map<Clave, number>();
  let puesto = 0;
  textos.forEach((texto, i) => {
    // «Álava» y «alava» empatan: entre ellas decide el siguiente criterio.
    if (i && comparador.compare(textos[i - 1], texto)) puesto += 1;
    puestos.set(texto, puesto);
  });
  return claves.map((clave) => (typeof clave === "string" ? puestos.get(clave)! : clave));
}

/**
 * Las filas ordenadas. Lo que no trae el dato va siempre al final, se ordene como se ordene.
 * A igualdad, lo que antes cierra y, si también hay cerradas, lo más reciente.
 */
export function ordenar(
  filas: readonly Fila[],
  orden: readonly Orden[],
  rotulo: RotuloValor,
  plazo: Plazo = "abiertas",
): Fila[] {
  const claves = orden.map(({ por }) => enCifras(filas.map((fila) => claveDe(fila, por, rotulo))));
  const haciaAtras = plazo !== "abiertas";
  const cierre = ({ medidas }: Fila) => (haciaAtras && medidas.cierre != null ? -medidas.cierre : medidas.cierre);
  // Sin el dato, `Infinity`; y `Infinity - Infinity` no es un número, y pasa al siguiente criterio.
  const dif = (a: number | null, b: number | null) => (a ?? Infinity) - (b ?? Infinity);
  return filas
    .map((_, i) => i)
    .sort((i, j) => {
      for (let k = 0; k < orden.length; k += 1) {
        const [x, y] = [claves[k][i], claves[k][j]];
        if (x === y) continue;
        if (x == null) return 1;
        if (y == null) return -1;
        return orden[k].desc ? y - x : x - y;
      }
      const [a, b] = [filas[i], filas[j]];
      // Sin hora publicada, detrás de las que la tienen ese mismo día.
      return dif(cierre(a), cierre(b)) || dif(a.cierra, b.cierra) || (a.id < b.id ? -1 : 1);
    })
    .map((i) => filas[i]);
}

/** «1 licitación», «264 licitaciones». */
export function cuantas(n: number, singular = "licitación", plural = "licitaciones"): string {
  return `${formatNumber(n)} ${n === 1 ? singular : plural}`;
}
