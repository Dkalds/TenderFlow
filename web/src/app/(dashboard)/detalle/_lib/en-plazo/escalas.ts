/** En qué tramos se reparte cada columna de cifras o fechas. Funciones puras, sin React. */
import type { Plazo } from "@/lib/plazo-licitaciones";
import { primerDiaDeMes } from "./calendario";
import { diaDeNumero, type Fila, type Magnitud } from "./filtros";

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
  adjudicado: EUROS,
  basados: EUROS,
  basados_organo: EUROS,
  baja: {
    cortes: [0, 2, 4, 6, 8, 10, 12, 15, 20, 25, 30, Infinity],
    ejes: [
      [5, "10%"],
      [8, "20%"],
    ],
    paso: 0.01,
  },
  baja_real: {
    // Por debajo de cero, las que se adjudicaron por algo más de su presupuesto.
    cortes: [-Infinity, 2, 5, 10, 15, 20, 25, 30, 40, 50, Infinity],
    ejes: [
      [3, "10%"],
      [7, "30%"],
    ],
    paso: 0.01,
  },
  ofertas: {
    cortes: [1, 2, 3, 4, 5, 6, 8, 10, 15, 20, Infinity],
    ejes: [
      [1, "2"],
      [4, "5"],
      [7, "10"],
    ],
    paso: 1,
  },
  esperadas: {
    cortes: [1, 2, 3, 4, 5, 6, 8, 10, Infinity],
    ejes: [
      [1, "2"],
      [4, "5"],
      [7, "10"],
    ],
    paso: 1,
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
/** Las de las abiertas: lo que importa está a días o semanas de hoy. */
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

/** Los años enteros que se ven antes de este; lo anterior va junto, y es poco. */
const ANIOS = 5;

/**
 * La de las cerradas, que son años de historia: por trimestres, todos igual de largos para que
 * el dibujo no crezca solo porque crezca el tramo. Con `porVenir`, detrás de hoy van las que
 * aún no han cerrado.
 */
function calendario(hoy: number, porVenir: boolean): Cortes {
  const [anio, mes] = diaDeNumero(hoy).split("-").map(Number);
  const cuantos = ANIOS * 4 + Math.ceil(mes / 3);
  const trimestres = Array.from({ length: cuantos }, (_, i) => primerDiaDeMes(anio - ANIOS, i * 3));
  const pasados = [-Infinity, ...trimestres.filter((dia) => !porVenir || dia < hoy)];
  const cortes = porVenir ? [...pasados, hoy, hoy + 15, Infinity] : [...pasados, Infinity];
  return {
    cortes,
    ejes: [
      [1, String(anio - ANIOS)],
      [1 + 4 * (ANIOS - 2), String(anio - 2)],
      [porVenir ? pasados.length : cortes.length - 1, "hoy"],
    ],
    paso: 1,
  };
}

/** Cuándo empieza y termina el contrato: por años, a los dos lados de este. */
function porAnios(hoy: number): Cortes {
  const anio = Number(diaDeNumero(hoy).slice(0, 4));
  return {
    cortes: [-Infinity, ...[-3, -2, -1, 0, 1, 2, 3, 4].map((n) => primerDiaDeMes(anio + n)), Infinity],
    ejes: [
      [4, String(anio)],
      [7, String(anio + 3)],
    ],
    paso: 1,
  };
}

function escalaDelScore(filas: readonly Fila[]): Escala {
  // Desde la decena donde empieza a haber licitaciones: media escala vacía no dice nada.
  const minimo = filas.reduce((menor, { medidas: { score } }) => Math.min(menor, score ?? menor), 95);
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

/** La escala de cada columna. `hoy` va en días desde 1970; `rotuloDia` escribe «15 ene». */
export function escalaDe(
  m: Magnitud,
  hoy: number,
  filas: readonly Fila[],
  rotuloDia: (dia: number) => string,
  plazo: Plazo = "abiertas",
): Escala {
  const cifras = CIFRAS[m];
  if (cifras) return aEscala(cifras);
  if (m === "score") return escalaDelScore(filas);
  if (plazo !== "abiertas" || m === "adjudicacion") {
    const delContrato = m === "inicio" || m === "fin";
    return aEscala(delContrato ? porAnios(hoy) : calendario(hoy, m === "cierre" && plazo === "todas"));
  }
  const fechas = FECHAS[m];
  if (fechas) {
    const [dias, ejes] = fechas;
    return aEscala({
      cortes: dias.map((dia) => hoy + dia),
      ejes: ejes.map(([i, dia]) => [i, dia ? rotuloDia(hoy + dia) : "hoy"]),
      paso: 1,
    });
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
