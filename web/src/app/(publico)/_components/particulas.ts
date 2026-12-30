/**
 * Las partículas de `red-particulas.ts`: cómo nacen, cómo se mueven y cómo se
 * apartan unas de otras. Aquí no se pinta nada.
 */

type Patron = "deriva" | "orbita" | "corriente";

export interface Particula {
  x: number;
  y: number;
  /** Centro de la órbita, que también deriva. */
  anclaX: number;
  anclaY: number;
  vx: number;
  vy: number;
  r: number;
  alfa: number;
  fase: number;
  brio: number;
  radio: number;
  patron: Patron;
  /** Cuánto la ilumina la onda ahora mismo, de 0 a 1. */
  brillo: number;
}

const PATRONES: readonly Patron[] = ["deriva", "orbita", "corriente"];
/** Sitios al azar que se prueban al nacer; se queda el más despejado. */
const INTENTOS_AL_NACER = 8;
/** Px que una partícula sale del lienzo antes de entrar por el borde contrario. */
export const MARGEN = 10;
/**
 * Distancia, en px, por debajo de la cual dos partículas se apartan. Algo más que
 * la distancia media entre ellas (unos 80): así también llenan los huecos. En un
 * marco grande crece con la `escala` de la red.
 */
const SEPARACION = 100;
/** Px por fotograma que se aparta cada una cuando casi se tocan. */
const EMPUJE = 0.8;

const azar = (min: number, max: number) => min + Math.random() * (max - min);

/** De varios sitios al azar, el que tiene más lejos a su vecina más próxima. */
function sitioDespejado(ancho: number, alto: number, otras: readonly Particula[]) {
  let mejor = { x: 0, y: 0 };
  let holgura = -1;
  for (let i = 0; i < INTENTOS_AL_NACER; i++) {
    const x = Math.random() * ancho;
    const y = Math.random() * alto;
    const cerca = Math.min(...otras.map((p) => Math.hypot(p.x - x, p.y - y)));
    if (cerca > holgura) {
      mejor = { x, y };
      holgura = cerca;
    }
  }
  return mejor;
}

export function nacer(ancho: number, alto: number, otras: readonly Particula[]): Particula {
  const { x, y } = sitioDespejado(ancho, alto, otras);
  const fase = azar(0, Math.PI * 2);
  const radio = azar(16, 70);
  return {
    x,
    y,
    anclaX: x - Math.cos(fase) * radio,
    anclaY: y - Math.sin(fase) * radio,
    vx: azar(-0.35, 0.35),
    vy: azar(-0.35, 0.35),
    r: azar(0.9, 2.4),
    alfa: azar(0.3, 0.7),
    fase,
    brio: azar(0.4, 1),
    radio,
    patron: PATRONES[Math.floor(Math.random() * PATRONES.length)],
    brillo: 0,
  };
}

/** Lo que sale por un borde entra por el contrario, con `margen` px de holgura. */
function envolver(valor: number, limite: number, margen: number): number {
  if (valor < -margen) return limite + margen;
  if (valor > limite + margen) return -margen;
  return valor;
}

/** La diferencia entre dos posiciones en un eje que se cierra sobre sí mismo. */
const porElCaminoCorto = (diferencia: number, vuelta: number) => diferencia - Math.round(diferencia / vuelta) * vuelta;

/** Campo de direcciones barato y suave: da trayectorias orgánicas. */
function rumbo(x: number, y: number, tiempo: number): number {
  return (Math.sin(x * 0.0021 + tiempo) + Math.cos(y * 0.0019 - tiempo * 0.8)) * Math.PI;
}

/** Lleva una partícula `dt` fotogramas más allá; `t` es el tiempo del campo de direcciones. */
export function avanzar(p: Particula, dt: number, t: number, ancho: number, alto: number) {
  switch (p.patron) {
    case "orbita": {
      p.anclaX = envolver(p.anclaX + p.vx * 0.25 * dt, ancho, p.radio + MARGEN);
      p.anclaY = envolver(p.anclaY + p.vy * 0.25 * dt, alto, p.radio + MARGEN);
      p.fase += 0.003 * p.brio * dt;
      p.x = p.anclaX + Math.cos(p.fase) * p.radio;
      p.y = p.anclaY + Math.sin(p.fase) * p.radio;
      break;
    }
    case "corriente": {
      const a = rumbo(p.x, p.y, t * 0.2);
      p.x = envolver(p.x + Math.cos(a) * p.brio * 0.5 * dt, ancho, MARGEN);
      p.y = envolver(p.y + Math.sin(a) * p.brio * 0.5 * dt, alto, MARGEN);
      break;
    }
    default: {
      p.x = envolver(p.x + p.vx * p.brio * dt, ancho, MARGEN);
      p.y = envolver(p.y + p.vy * p.brio * dt, alto, MARGEN);
    }
  }
}

/** Aparta a las que están demasiado juntas, más cuanto más cerca. */
export function separar(particulas: readonly Particula[], dt: number, ancho: number, alto: number, escala: number) {
  const separacion = SEPARACION * escala;
  for (let i = 0; i < particulas.length; i++) {
    const a = particulas[i];
    for (let j = i + 1; j < particulas.length; j++) {
      const b = particulas[j];
      // Por el camino corto, que puede cruzar un borde: si no, a las del borde
      // solo las empujan hacia fuera y rebotan de un lado al otro.
      const dx = porElCaminoCorto(a.x - b.x, ancho + 2 * MARGEN);
      const dy = porElCaminoCorto(a.y - b.y, alto + 2 * MARGEN);
      const d2 = dx * dx + dy * dy;
      if (d2 === 0 || d2 >= separacion * separacion) continue;
      const d = Math.sqrt(d2);
      const paso = (EMPUJE * dt * (1 - d / separacion)) / d;
      desplazar(a, dx * paso, dy * paso);
      desplazar(b, -dx * paso, -dy * paso);
    }
  }
}

function desplazar(p: Particula, dx: number, dy: number) {
  p.x += dx;
  p.y += dy;
  p.anclaX += dx;
  p.anclaY += dy;
}
