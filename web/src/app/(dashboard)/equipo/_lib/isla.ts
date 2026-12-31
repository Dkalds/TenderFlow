/**
 * La isla de Equipo › Personas: cuatro alturas, una por rol, y el mar alrededor.
 * Aquí solo está la geometría; quién va en cada sitio lo dice `personas.ts`.
 */

interface Elipse {
  cx: number;
  cy: number;
  rx: number;
  ry: number;
}
export interface Punto {
  x: number;
  y: number;
}

export interface Isla {
  ancho: number;
  alto: number;
  /** De la playa a la cima. */
  alturas: readonly Elipse[];
  /** Los sitios de cada altura, en el orden en que se ocupan. */
  sitios: readonly (readonly Punto[])[];
  /** Donde esperan las invitaciones. */
  mar: readonly Punto[];
  /** Cuánto se separan de la playa las dos curvas del agua. */
  oleaje: readonly [number, number];
}

const elipse = (cx: number, cy: number, rx: number, ry: number): Elipse => ({ cx, cy, rx, ry });
const puntos = (...pares: [number, number][]): Punto[] => pares.map(([x, y]) => ({ x, y }));

export const ISLA_ANCHA: Isla = {
  ancho: 920,
  alto: 694,
  alturas: [
    elipse(470, 376, 420, 238),
    elipse(530, 354, 322, 194),
    elipse(606, 302, 208, 124),
    elipse(664, 264, 108, 78),
  ],
  sitios: [
    puntos([140, 392], [232, 496], [360, 556], [540, 574], [716, 540]),
    puntos([312, 364], [408, 438], [560, 463], [716, 446], [330, 268]),
    puntos([474, 318], [572, 345], [676, 356]),
    // El segundo es por si acaso: desde la pantalla solo hay una propiedad.
    puntos([664, 250], [740, 292]),
  ],
  mar: puntos([92, 590], [846, 616], [44, 250], [600, 664]),
  oleaje: [62, 34],
};

export const ISLA_ESTRECHA: Isla = {
  ancho: 390,
  alto: 506,
  alturas: [elipse(196, 236, 176, 168), elipse(208, 218, 138, 126), elipse(222, 190, 96, 84), elipse(234, 156, 52, 46)],
  sitios: [
    puntos([72, 292], [120, 352], [200, 378], [284, 346]),
    puntos([118, 226], [150, 288], [230, 304], [306, 252], [112, 168]),
    puntos([176, 176], [212, 232], [282, 216]),
    puntos([236, 148], [276, 158]),
  ],
  mar: puntos([56, 424], [312, 424], [196, 430], [40, 60]),
  oleaje: [30, 16],
};

const VERTICES = 14;

/** Una elipse deformada, para que parezca una curva de nivel y no una pieza de geometría. */
export function mancha({ cx, cy, rx, ry }: Elipse, deforme: number): string {
  const borde = Array.from({ length: VERTICES }, (_, i) => {
    const a = (2 * Math.PI * i) / VERTICES;
    const r = 1 + deforme * (Math.sin(2 * a + 1.1) * 0.7 + Math.sin(3 * a + 0.4) * 0.6 + Math.sin(5 * a + 2.2) * 0.35);
    return { x: cx + rx * r * Math.cos(a), y: cy + ry * r * Math.sin(a) };
  });
  const en = (i: number) => borde[(i + VERTICES) % VERTICES];
  const n = (valor: number) => valor.toFixed(1);
  const tramos = borde.map((desde, i) => {
    const [antes, hasta, despues] = [en(i - 1), en(i + 1), en(i + 2)];
    const salida = `${n(desde.x + (hasta.x - antes.x) / 6)} ${n(desde.y + (hasta.y - antes.y) / 6)}`;
    const llegada = `${n(hasta.x - (despues.x - desde.x) / 6)} ${n(hasta.y - (despues.y - desde.y) / 6)}`;
    return `C${salida} ${llegada} ${n(hasta.x)} ${n(hasta.y)}`;
  });
  return `M${n(borde[0].x)} ${n(borde[0].y)}${tramos.join("")}Z`;
}

/** La deformación de cada altura: menos cuanto más arriba, para que las curvas no se crucen. */
export const deformeDe = (altura: number) => 0.055 - altura * 0.006;

/** Las dos curvas intermedias entre una altura y la siguiente. */
export function curvasEntre(isla: Isla, altura: number): string[] {
  const [abajo, arriba] = [isla.alturas[altura], isla.alturas[altura + 1]];
  return [1 / 3, 2 / 3].map((t) => {
    const entre = (clave: keyof Elipse) => abajo[clave] + (arriba[clave] - abajo[clave]) * t;
    return mancha({ cx: entre("cx"), cy: entre("cy"), rx: entre("rx"), ry: entre("ry") }, deformeDe(altura + t));
  });
}

/** La altura en la que cae un punto; `null` es el agua. */
export function alturaEn(isla: Isla, { x, y }: Punto): number | null {
  const altura = isla.alturas.findLastIndex(({ cx, cy, rx, ry }) => ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 <= 1);
  return altura < 0 ? null : altura;
}

/**
 * Quién cabe en unos sitios y cuántos se quedan fuera. Con más gente que sitios, el
 * último es para el «+3» que lleva a la lista.
 */
export function repartir<T>(gente: readonly T[], sitios: number): { caben: T[]; fuera: number } {
  if (gente.length <= sitios) return { caben: [...gente], fuera: 0 };
  return { caben: gente.slice(0, sitios - 1), fuera: gente.length - sitios + 1 };
}
