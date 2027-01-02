/**
 * Los repartos que van en la cabecera de cada columna: cuántas licitaciones hay por
 * valor y por tramo, con los demás filtros puestos. Funciones puras, sin React.
 */
import type { Escala } from "./escalas";
import { conCorte, esLugar, pasa, type Dimension, type Fila, type Filtros, type Magnitud, type Tramo } from "./filtros";

export interface ValorDeColumna {
  valor: string;
  /** Las que hay con los demás filtros puestos. */
  n: number;
  /** Las que hay sin filtros. */
  total: number;
  dentro: boolean;
  fuera: boolean;
}

/** Las que casan con el texto y la etiqueta, que los resuelve el servidor; `null`, todas. */
export type Casan = ReadonlySet<string> | null;

/** Uno para todas las comparaciones: hay columnas con miles de empresas. */
const alfabetico = new Intl.Collator("es").compare;

/**
 * Los valores de una columna, de más a menos sobre el total y no sobre lo filtrado:
 * así la lista no cambia de orden mientras se marca, y se acierta en el siguiente.
 * Con una comunidad elegida, sus provincias van antes que las demás.
 */
export function valoresDe(filas: readonly Fila[], filtros: Filtros, d: Dimension, casan: Casan = null) {
  const { si, no } = filtros.cortes[d];
  const cuenta = new Map<string, { n: number; total: number }>();
  const cerca = new Set<string>();
  // El lugar son dos columnas que se leen juntas: cuenta las que saldrían al elegir también ese sitio.
  const conSitio = new Map<string, Filtros>();
  const con = ({
    valores: {
      [d]: [sitio],
    },
  }: Fila) => {
    if (!esLugar(d)) return filtros;
    const suyos = conSitio.get(sitio) ?? conCorte(filtros, d, { si: [...si, sitio], no });
    conSitio.set(sitio, suyos);
    return suyos;
  };
  for (const fila of filas) {
    const pasaLosDemas = (!casan || casan.has(fila.id)) && pasa(fila, con(fila), d);
    if (d === "provincia" && filtros.cortes.ccaa.si.includes(fila.valores.ccaa[0])) cerca.add(fila.valores[d][0]);
    for (const valor of fila.valores[d]) {
      let suya = cuenta.get(valor);
      if (!suya) cuenta.set(valor, (suya = { n: 0, total: 0 }));
      suya.total += 1;
      // Con dos tecnologías, la que está fuera se lleva la licitación aunque se elija la otra.
      if (pasaLosDemas && !(no.length && fila.valores[d].some((otro) => otro !== valor && no.includes(otro)))) {
        suya.n += 1;
      }
    }
  }
  // Un valor elegido que hoy no tiene ninguna sigue en la lista: si no, no habría dónde quitarlo.
  for (const valor of [...si, ...no]) if (!cuenta.has(valor)) cuenta.set(valor, { n: 0, total: 0 });
  return [...cuenta]
    .map(([valor, { n, total }]): ValorDeColumna => ({
      valor,
      n,
      total,
      dentro: si.includes(valor),
      fuera: no.includes(valor),
    }))
    .sort(
      (a, b) =>
        Number(cerca.has(b.valor)) - Number(cerca.has(a.valor)) || b.total - a.total || alfabetico(a.valor, b.valor),
    );
}

/** Los que caben en la cabecera: los primeros, y los que llevan filtro aunque no lo sean. */
export function valoresALaVista(valores: readonly ValorDeColumna[], caben: number): ValorDeColumna[] {
  const conFiltro = valores
    .slice(caben)
    .filter((v) => v.dentro || v.fuera)
    .slice(0, caben);
  return [...valores.slice(0, caben - conFiltro.length), ...conFiltro];
}

/** En qué tramo cae un valor; `-1` si queda antes del primero. */
export function casillaDe({ cortes }: Escala, valor: number): number {
  for (let i = cortes.length - 2; i >= 0; i -= 1) if (valor >= cortes[i]) return i;
  return -1;
}

/** El filtro que dejan los tramos de `a` a `b`, en el orden en que se arrastre. En los extremos no acota. */
export function tramoEntre({ cortes, paso }: Escala, a: number, b: number): Tramo {
  const [i, j] = a <= b ? [a, b] : [b, a];
  return [i === 0 ? null : cortes[i], j === cortes.length - 2 ? null : redondeado(cortes[j + 1] - paso)];
}

/** 100.000 − 0,01 en coma flotante sale con cola. */
const redondeado = (v: number) => Math.round(v * 100) / 100;

/** Las casillas que cubre un filtro, para pintarlo; `null` si no hay. */
export function casillasDe(escala: Escala, [desde, hasta]: Tramo): readonly [number, number] | null {
  if (desde == null && hasta == null) return null;
  const ultima = escala.cortes.length - 2;
  const a = desde == null ? 0 : Math.max(0, casillaDe(escala, desde));
  const b = hasta == null ? ultima : Math.max(0, casillaDe(escala, hasta));
  return [a, Math.max(a, b)];
}

/**
 * El filtro al llevar a `casilla` uno de sus extremos (0, desde; 1, hasta). El otro se
 * queda como está: puede venir escrito («hasta 130.000 €») y no coincidir con un tramo.
 */
export function tramoMovido(escala: Escala, tramo: Tramo, extremo: 0 | 1, casilla: number): Tramo {
  const [a, b] = casillasDe(escala, tramo) ?? [0, escala.cortes.length - 2];
  if (extremo === 0)
    return casilla > b ? tramoEntre(escala, b, casilla) : [tramoEntre(escala, casilla, b)[0], tramo[1]];
  return casilla < a ? tramoEntre(escala, casilla, a) : [tramo[0], tramoEntre(escala, a, casilla)[1]];
}

export interface Reparto {
  /** Cuántas hay en cada tramo sin filtros. */
  total: readonly number[];
  /** Cuántas quedan con los demás filtros puestos. */
  ahora: readonly number[];
  /** De las que pasan los demás filtros, las que no publican el dato. */
  sinDato: number;
}

export function repartoDe(
  filas: readonly Fila[],
  filtros: Filtros,
  m: Magnitud,
  escala: Escala,
  casan: Casan = null,
): Reparto {
  const total = new Array<number>(escala.cortes.length - 1).fill(0);
  const ahora = new Array<number>(escala.cortes.length - 1).fill(0);
  let sinDato = 0;
  for (const fila of filas) {
    const v = fila.medidas[m];
    const dentro = (!casan || casan.has(fila.id)) && pasa(fila, filtros, m);
    const i = v == null ? -1 : casillaDe(escala, v);
    if (i < 0) {
      if (v == null && dentro) sinDato += 1;
      continue;
    }
    total[i] += 1;
    if (dentro) ahora[i] += 1;
  }
  return { total, ahora, sinDato };
}
