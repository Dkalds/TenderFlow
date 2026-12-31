/**
 * La geometría del mar de «Qué busco»: a la derecha, más importe; más hondo,
 * más puntuación. El importe va en escala logarítmica, de 1.000 € a 100 M €.
 */

import type { Schemas } from "@/lib/api-types";
import type { BandaPuntuacion } from "@/components/console/chip-banda";

export type Punto = Schemas["PuntoDelPerfil"];

/** Unidades del `viewBox`. El alto es también el que se pinta: 270 px. */
export const LIENZO = { ancho: 1000, alto: 270 } as const;

/** Los importes a los que salta el deslizador. Los de los extremos son «sin límite». Espejo de `PASOS_IMPORTE` del backend. */
export const PASOS_IMPORTE = [
  1e3, 2e3, 5e3, 1e4, 2e4, 3e4, 4e4, 5e4, 75e3, 1e5, 15e4, 2e5, 3e5, 5e5, 75e4, 1e6, 15e5, 2e6, 3e6, 4e6, 5e6, 75e5,
  1e7, 15e6, 2e7, 3e7, 5e7, 1e8,
] as const;
const [MINIMO] = PASOS_IMPORTE;
const MAXIMO = PASOS_IMPORTE[PASOS_IMPORTE.length - 1];

/** Posición de un importe en el eje, de 0 a 100. */
export function posicionDeImporte(importe: number): number {
  return Math.min(100, Math.max(0, Math.log10(importe / MINIMO) * 20));
}

/** El importe de paso más cercano a una posición del eje. En su extremo, ese tope no limita nada (`null`). */
export function importeEnPosicion(posicion: number, tope: "importe_min" | "importe_max"): number | null {
  const [sinLimite, ajeno] = tope === "importe_min" ? [MINIMO, MAXIMO] : [MAXIMO, MINIMO];
  const paso = PASOS_IMPORTE.filter((p) => p !== ajeno).reduce((mejor, otro) =>
    Math.abs(posicionDeImporte(otro) - posicion) < Math.abs(posicionDeImporte(mejor) - posicion) ? otro : mejor,
  );
  return paso === sinLimite ? null : paso;
}

/** El paso siguiente o el anterior a una posición, para mover el deslizador con el teclado. */
export function posicionVecina(posicion: number, signo: 1 | -1): number {
  const posiciones = PASOS_IMPORTE.map(posicionDeImporte);
  // Media centésima de holgura: la posición de un paso no vuelve exacta de un logaritmo.
  const vecina =
    signo > 0 ? posiciones.find((p) => p > posicion + 0.005) : posiciones.findLast((p) => p < posicion - 0.005);
  return vecina ?? posicion;
}

const acotar = (valor: number, minimo: number, maximo: number) => Math.min(maximo, Math.max(minimo, valor));

/** Sin importe publicado, en la orilla izquierda. */
export function xDeImporte(importe: number | null): number {
  return importe ? acotar(posicionDeImporte(importe) * 10, 9, 991) : 9;
}

export function yDeScore(score: number): number {
  return acotar(10 + (score - 22) * 3.75, 5, 264);
}

function ola(y: number, altura: number, largo: number): string {
  const puntos = Array.from({ length: LIENZO.ancho / 20 + 1 }, (_, i) => {
    const x = i * 20;
    return `${x} ${(y + altura * Math.sin(x / largo + y / 9)).toFixed(1)}`;
  });
  return `M${puntos.join("L")}`;
}

const agua = (y: number, altura: number, largo: number) =>
  `${ola(y, altura, largo)}L${LIENZO.ancho} ${LIENZO.alto}L0 ${LIENZO.alto}Z`;

export const SUPERFICIE = ola(4, 2, 53);

/** Las aguas, de la orilla al fondo: cada una es una banda de puntuación. */
export const AGUAS: readonly {
  banda: BandaPuntuacion;
  clave: "tibia" | "atractiva" | "caliente";
  rotulo: string;
  dibujo: string;
  /** A qué altura va su rótulo. */
  y: number;
}[] = [
  { banda: "Tibia", clave: "tibia", rotulo: "Tibias", dibujo: agua(4, 2, 53), y: 8 },
  {
    banda: "Atractiva",
    clave: "atractiva",
    rotulo: "Atractivas",
    dibujo: agua(yDeScore(50), 1.6, 47),
    y: yDeScore(50) + 7,
  },
  {
    banda: "Caliente",
    clave: "caliente",
    rotulo: "Calientes",
    dibujo: agua(yDeScore(75), 1.6, 61),
    y: yDeScore(75) + 7,
  },
];

export interface Sitio {
  x: number;
  y: number;
}

/** Un trazo de puntos redondos: cada uno es un segmento de largo casi cero con las puntas redondeadas. */
export function trazoDePuntos(sitios: readonly Sitio[]): string {
  return sitios.map(({ x, y }) => `M${x.toFixed(1)} ${y.toFixed(1)}h.01`).join("");
}

/** Cuánto se puede errar con el puntero, en píxeles. */
const ALCANCE = 22;
/** Con dos a tiro, gana la que es para ti. */
const PREFERENCIA = 90;

/** El punto que se señala, o -1. `ancho` y `alto` son los del dibujo en pantalla, y `x` e `y`, dentro de él. */
export function puntoSenalado(
  sitios: readonly Sitio[],
  preferido: (i: number) => boolean,
  { x, y, ancho, alto }: { x: number; y: number; ancho: number; alto: number },
): number {
  let mejor = -1;
  let distancia = ALCANCE ** 2;
  sitios.forEach((sitio, i) => {
    const d =
      ((sitio.x / LIENZO.ancho) * ancho - x) ** 2 +
      ((sitio.y / LIENZO.alto) * alto - y) ** 2 -
      (preferido(i) ? PREFERENCIA : 0);
    if (d < distancia) {
      distancia = d;
      mejor = i;
    }
  });
  return mejor;
}
