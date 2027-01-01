/**
 * Los repartos que van en la cabecera de cada columna: cuántas licitaciones hay por
 * valor y por tramo, con los demás filtros puestos. Funciones puras, sin React.
 */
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

/**
 * Los valores de una columna, de más a menos sobre el total y no sobre lo filtrado:
 * así la lista no cambia de orden mientras se marca, y se acierta en el siguiente.
 * Con una comunidad elegida, sus provincias van antes que las demás.
 */
export function valoresDe(filas: readonly Fila[], filtros: Filtros, d: Dimension, casan: Casan = null) {
  const { si, no } = filtros.cortes[d];
  const cuenta = new Map<string, { n: number; total: number }>();
  const cerca = new Set<string>();
  for (const fila of filas) {
    // El lugar son dos columnas que se leen juntas: cuenta las que saldrían al elegir también ese sitio.
    const con = esLugar(d) ? conCorte(filtros, d, { si: [...si, fila.valores[d][0]], no }) : filtros;
    const pasaLosDemas = (!casan || casan.has(fila.id)) && pasa(fila, con, d);
    if (d === "provincia" && filtros.cortes.ccaa.si.includes(fila.valores.ccaa[0])) cerca.add(fila.valores[d][0]);
    for (const valor of fila.valores[d]) {
      const previo = cuenta.get(valor) ?? { n: 0, total: 0 };
      // Con dos tecnologías, la que está fuera se lleva la licitación aunque se elija la otra.
      const saldria = pasaLosDemas && !fila.valores[d].some((otro) => otro !== valor && no.includes(otro));
      cuenta.set(valor, { n: previo.n + (saldria ? 1 : 0), total: previo.total + 1 });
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
        Number(cerca.has(b.valor)) - Number(cerca.has(a.valor)) ||
        b.total - a.total ||
        a.valor.localeCompare(b.valor, "es"),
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

/**
 * Los tramos de una columna de cifras. `cortes` tiene uno más que tramos hay, y el
 * tramo `i` va de `cortes[i]` incluido a `cortes[i + 1]` sin incluir. `xs` dice dónde
 * cae cada corte en el dibujo, de 0 a 1.
 */
export interface Escala {
  cortes: readonly number[];
  xs: readonly number[];
  ejes: readonly { x: number; rotulo: string }[];
  /** Cuánto se resta al corte para decir «hasta»: un día, un punto o un céntimo. */
  paso: number;
  /** El último tramo junta todo lo que queda: se dibuja aparte y a su propia altura. */
  resto: boolean;
}

const iguales = (n: number) => Array.from({ length: n + 1 }, (_, i) => i / n);

/** Tramos igual de anchos, estén donde estén sus cortes. `ejes`: qué se rotula bajo cada corte, por su puesto. */
interface Cortes {
  cortes: readonly number[];
  ejes: readonly (readonly [number, string])[];
  paso: number;
}
const aEscala = ({ cortes, ejes, paso }: Cortes): Escala => {
  const xs = iguales(cortes.length - 1);
  return { cortes, xs, ejes: ejes.map(([i, rotulo]) => ({ x: xs[i], rotulo })), paso, resto: false };
};

const EUROS: Cortes = {
  cortes: [0, 2e3, 5e3, 1e4, 2e4, 5e4, 1e5, 2e5, 5e5, 1e6, 2e6, 5e6, 1e7, 2e7, 5e7, 1e8, 2e8, Infinity],
  ejes: [
    [3, "10 mil"],
    [9, "1 M €"],
    [15, "100 M"],
  ],
  paso: 0.01,
};
const CIFRAS: Partial<Record<Magnitud, Cortes>> = {
  importe: EUROS,
  con_iva: EUROS,
  valor: EUROS,
  baja: {
    cortes: [0, 2, 4, 6, 8, 10, 12, 15, 20, 25, 30, Infinity],
    ejes: [
      [5, "10%"],
      [8, "20%"],
    ],
    paso: 0.01,
  },
  precio: {
    // Las que solo miran el precio, aparte.
    cortes: [0, 10, 20, 30, 40, 50, 60, 70, 80, 90, 100, Infinity],
    ejes: [
      [5, "50%"],
      [10, "100%"],
    ],
    paso: 0.01,
  },
  lotes: {
    cortes: [0, 1, 2, 3, 4, 5, 6, 8, 10, 15, 20, Infinity],
    ejes: [
      [1, "1"],
      [5, "5"],
      [8, "10"],
    ],
    paso: 1,
  },
  duracion: {
    cortes: [0, 1, 3, 6, 9, 12, 18, 24, 36, 48, 60, Infinity],
    ejes: [
      [5, "1 año"],
      [9, "4 años"],
    ],
    paso: 0.01,
  },
};

const DIAS_CIERRE = 38;
/** El ancho del «después», en días: lo justo para poder pulsarlo. */
const ANCHO_RESTO = 6;
/** Los cortes de una fecha, en días desde hoy, y cuáles se rotulan. */
type Dias = readonly [cortes: readonly number[], ejes: readonly (readonly [number, number])[]];
const PASADO: Dias = [
  [-Infinity, -42, -35, -28, -21, -18, -15, -12, -9, -7, -5, -3, -1, 1],
  [
    [4, -21],
    [9, -7],
    [13, 0],
  ],
];
const FECHAS: Partial<Record<Magnitud, Dias>> = {
  publicacion: PASADO,
  cambio: PASADO,
  llegada: PASADO,
  inicio: [
    [-Infinity, 0, 30, 60, 90, 120, 180, 270, 365, Infinity],
    [
      [1, 0],
      [5, 120],
    ],
  ],
  fin: [
    [-Infinity, 180, 365, 545, 730, 1095, 1460, 1825, Infinity],
    [
      [2, 365],
      [6, 1460],
    ],
  ],
};

/** La escala de cada columna. `hoy` va en días desde 1970; `rotuloDia` escribe «15 ene». */
export function escalaDe(m: Magnitud, hoy: number, filas: readonly Fila[], rotuloDia: (dia: number) => string): Escala {
  const cifras = CIFRAS[m];
  if (cifras) return aEscala(cifras);
  const fechas = FECHAS[m];
  if (fechas) {
    const [dias, ejes] = fechas;
    return aEscala({
      cortes: dias.map((dia) => hoy + dia),
      ejes: ejes.map(([i, dia]) => [i, dia ? rotuloDia(hoy + dia) : "hoy"]),
      paso: 1,
    });
  }
  if (m === "score") {
    // Desde la decena donde empieza a haber licitaciones: media escala vacía no dice nada.
    const minimo = Math.min(95, ...filas.flatMap((f) => f.medidas.score ?? []));
    const inicio = Math.max(0, Math.floor(minimo / 10) * 10);
    const cortes = [...Array.from({ length: (100 - inicio) / 5 }, (_, i) => inicio + i * 5), 101];
    const xs = iguales(cortes.length - 1);
    return {
      cortes,
      xs,
      ejes: [50, 75].flatMap((v) => (v > inicio ? [{ x: xs[(v - inicio) / 5], rotulo: String(v) }] : [])),
      paso: 1,
      resto: false,
    };
  }
  const ancho = DIAS_CIERRE + ANCHO_RESTO;
  return {
    cortes: [...Array.from({ length: DIAS_CIERRE + 1 }, (_, i) => hoy + i), Infinity],
    xs: [...Array.from({ length: DIAS_CIERRE + 1 }, (_, i) => i / ancho), 1],
    ejes: [
      { x: 0, rotulo: "hoy" },
      { x: 14 / ancho, rotulo: rotuloDia(hoy + 14) },
      { x: 1, rotulo: "después" },
    ],
    paso: 1,
    resto: true,
  };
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
