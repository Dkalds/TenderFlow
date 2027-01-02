/**
 * La geometría del faro de Mi Watchlist, en las unidades de su lienzo.
 *
 * Cada regla es un haz de luz y lo lejos que queda un punto del faro son los días
 * que faltan para que cierre. Todo son funciones puras que devuelven coordenadas
 * o el `d` de un trazo; quién las pinta y de qué color es de `faro-dibujo.tsx`.
 */

export const LIENZO = { ancho: 1348, alto: 404 } as const;
/** Dónde está la lámpara. */
export const LAMPARA = { x: 640, y: 198 } as const;

/** Lo que cierra hoy queda a esta distancia; lo de `TOPE_DIAS` o más, justo antes de `ALCANCE`. */
const CERCA = 96;
const ALCANCE = 492;
const TOPE_DIAS = 42;
/** Donde empieza la luz, ya fuera de la lámpara. */
const NACE = 24;
/** Medio ángulo de todo lo que ilumina el faro, en radianes. */
export const ABERTURA = 0.394;

/** Las distancias que llevan rótulo. */
export const MARCAS = [
  { dias: 0, texto: "hoy" },
  { dias: 7, texto: "7 días" },
  { dias: 14, texto: "14 días" },
  { dias: 30, texto: "30 días" },
] as const;

export interface Coordenada {
  x: number;
  y: number;
}
/** Los dos ángulos que lo cierran, de arriba abajo. */
export type Arco = readonly [number, number];

/** Más aire entre lo que cierra pronto, que es lo que hay que distinguir. */
export function distancia(dias: number): number {
  const acotado = Math.min(Math.max(dias, 0), TOPE_DIAS);
  return CERCA + (ALCANCE - CERCA - 10) * Math.sqrt(acotado / TOPE_DIAS);
}

export function sitio(angulo: number, lejos: number): Coordenada {
  return { x: LAMPARA.x + lejos * Math.cos(angulo), y: LAMPARA.y + lejos * Math.sin(angulo) };
}

/**
 * El haz `k` de `n`. Se reparten a partes iguales en vertical, no en ángulo: así
 * cada uno acaba a la altura de su placa, que son filas iguales.
 */
export function arcoDe(k: number, n: number, abertura = ABERTURA): Arco {
  const alto = Math.sin(abertura);
  const rendija = n > 1 ? 0.006 : 0;
  return [Math.asin(alto * (-1 + (2 * k) / n) + rendija), Math.asin(alto * (-1 + (2 * (k + 1)) / n) - rendija)];
}

/** El mismo sitio con el abanico a otra abertura: a la misma distancia, `factor` veces su altura sobre la lámpara. */
export function entornar({ x, y }: Coordenada, factor: number): Coordenada {
  const lejos = Math.hypot(x - LAMPARA.x, y - LAMPARA.y);
  return sitio(Math.asin(((y - LAMPARA.y) / lejos) * factor), lejos);
}

const num = (valor: number) => Math.round(valor * 10) / 10;
const par = ({ x, y }: Coordenada) => `${num(x)} ${num(y)}`;

/** El trozo de un haz entre dos distancias. */
function tramo([arriba, abajo]: Arco, desde: number, hasta: number): string {
  return `M${par(sitio(arriba, desde))}L${par(sitio(arriba, hasta))}A${num(hasta)} ${num(hasta)} 0 0 1 ${par(sitio(abajo, hasta))}L${par(sitio(abajo, desde))}A${num(desde)} ${num(desde)} 0 0 0 ${par(sitio(arriba, desde))}Z`;
}

/** Un haz por franjas de plazo, de la más cercana a la más lejana. */
export function franjas(arco: Arco): string[] {
  const cortes = [NACE, distancia(7), distancia(14), distancia(30), ALCANCE];
  return cortes.slice(1).map((hasta, i) => tramo(arco, cortes[i], hasta));
}

/** Lo que sigue del haz hasta el borde, recto: es el fondo de su placa. */
export function cola([arriba, abajo]: Arco): string {
  const [a, b] = [sitio(arriba, ALCANCE), sitio(abajo, ALCANCE)];
  return `M${par(a)}L${LIENZO.ancho} ${num(a.y)}L${LIENZO.ancho} ${num(b.y)}L${par(b)}A${ALCANCE} ${ALCANCE} 0 0 0 ${par(a)}Z`;
}

/** Del centro del haz hacia sus bordes, a un lado y a otro. */
const DESVIOS = [0, 0.5, -0.5, 1, -1, 0.25, -0.25, 0.75, -0.75];
/** Entre el centro de dos puntos, para que no se tapen. */
const HUECO = 15;
/** Entre dos rótulos, que van en una línea a la altura de su punto. */
const RENGLON = 21;

/**
 * Un sitio por punto, en el orden en que llegan: la distancia la mandan los días,
 * y el ángulo es el primero que no pisa a los que ya están. Si no cabe en
 * ninguno, el que menos, y entonces no va `holgado`.
 *
 * Con `rotulados`, lo que no se puede pisar es el renglón de cada uno.
 */
export function repartir(
  dias: readonly number[],
  [arriba, abajo]: Arco,
  rotulados = false,
): (Coordenada & { holgado: boolean })[] {
  const medio = (arriba + abajo) / 2;
  const holgura = ((abajo - arriba) / 2) * 0.8;
  const minimo = rotulados ? RENGLON : HUECO;
  const puestos: (Coordenada & { holgado: boolean })[] = [];
  for (const plazo of dias) {
    let mejor: Coordenada | null = null;
    let mejorHueco = -1;
    for (const desvio of DESVIOS) {
      const candidato = sitio(medio + desvio * holgura, distancia(plazo));
      const hueco = Math.min(
        Infinity,
        ...puestos.map((p) => Math.hypot(rotulados ? 0 : p.x - candidato.x, p.y - candidato.y)),
      );
      if (hueco > mejorHueco) [mejor, mejorHueco] = [candidato, hueco];
      if (hueco >= minimo) break;
    }
    if (mejor) puestos.push({ ...mejor, holgado: mejorHueco >= minimo });
  }
  return puestos;
}

const suave = (desde: number, hasta: number, x: number) => {
  const t = Math.min(1, Math.max(0, (x - desde) / (hasta - desde)));
  return t * t * (3 - 2 * t);
};

/** El filo de la costa sobre la que está el faro; `mar` lo aleja hacia el agua, en paralelo. */
export function costa(mar = 0): string {
  const puntos: string[] = [];
  for (let x = -6; x <= LIENZO.ancho + 6; x += 16) {
    const cae = suave(628 + mar * 0.7, 752 + mar * 1.75, x);
    const y =
      354 -
      26 * suave(120, 620, x) -
      mar * 0.62 +
      cae * (118 + mar * 0.62) +
      3.5 * Math.sin(x / 31 + mar / 40) +
      2 * Math.sin(x / 12);
    puntos.push(`${x} ${num(y)}`);
  }
  return `M${puntos.join("L")}`;
}

/** La tierra que hay detrás de ese filo. */
export const tierra = (adentro = 0) => `${costa(-adentro)}L${LIENZO.ancho + 6} 440L-6 440Z`;
