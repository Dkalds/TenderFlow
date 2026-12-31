/**
 * Nombre legible de cada dimensión del score.
 *
 * Las claves son las que emite `services/analytics/scoring.py`. Una dimensión
 * nueva sin entrada aquí se pinta con su clave cruda —fea pero honesta— en vez
 * de desaparecer del desglose, que dejaría un total sin explicar.
 */
const DESGLOSE_LABELS: Record<string, string> = {
  importe: "Importe",
  plazo: "Plazo",
  competencia: "Competencia",
  margen: "Margen esperado",
  afinidad: "Afinidad",
  senal_tecnica: "Señal técnica",
  riesgo: "Riesgo",
};

/** Orden estable: el del scoring, no el que devuelva `Object.entries`. */
const ORDEN = Object.keys(DESGLOSE_LABELS);

export interface FilaDesglose {
  dimension: string;
  nombre: string;
  puntos: number;
  /** Puntos que daría la dimensión entera. Sin él, el backend no lo mandó o es el riesgo, que resta. */
  maximo: number | null;
  /** Cuánto de su máximo consigue, de 0 a 1; sin máximo, sobre los 100 del total. */
  parte: number;
  /** Qué significa un cero que no es una mala nota; sustituye a la cifra. */
  nota: string | null;
}

function notaDeCero(dimension: string, puntos: number, peso: number | undefined): string | null {
  if (dimension === "riesgo") return puntos === 0 ? "Sin penalización" : null;
  return peso === 0 ? "No puntúa en tu perfil" : null;
}

const FRASE_DEL_TOTAL = /^Puntúa \d+ sobre 100\.$/;

/** Las frases que explican la puntuación, sin la del total: esa cifra ya la dice la cota. */
export function frasesDelDesglose(explicacion: string[] | undefined): string[] {
  return (explicacion ?? []).filter((frase) => !FRASE_DEL_TOTAL.test(frase));
}

/** El desglose en el orden del scoring, con las dimensiones desconocidas al final. */
export function filasDesglose(
  desglose: Record<string, number> | undefined,
  pesos?: Record<string, number>,
): FilaDesglose[] {
  const puesto = (dimension: string) => (ORDEN.includes(dimension) ? ORDEN.indexOf(dimension) : ORDEN.length);
  return Object.entries(desglose ?? {})
    .sort(([a], [b]) => puesto(a) - puesto(b) || a.localeCompare(b))
    .map(([dimension, puntos]) => {
      const maximo = pesos?.[dimension] || null;
      return {
        dimension,
        nombre: DESGLOSE_LABELS[dimension] ?? dimension,
        puntos,
        maximo,
        parte: Math.max(0, Math.min(1, puntos / (maximo ?? 100))),
        nota: notaDeCero(dimension, puntos, pesos?.[dimension]),
      };
    });
}
