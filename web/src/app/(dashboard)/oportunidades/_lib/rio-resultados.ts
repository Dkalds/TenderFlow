/**
 * La geometría del río de «Resultados»: entra todo lo identificado y se reparte
 * en brazos. El ancho de cada uno es cuántas oportunidades lleva, a la misma
 * escala; los que no llegan al mar (retiradas y perdidas) se hunden en tierra.
 *
 * Como en `rio.ts`: cadenas para `<path d>`, sin tocar el DOM, y las ondas de la
 * orilla son dibujo y no dato.
 */
import type { Embudo } from "./embudo";
import { cerrar, punto, suave } from "./rio";

/** El lienzo de escritorio; el SVG se estira, así que lo de encima se coloca en %. */
export const LIENZO_RESULTADOS = { ancho: 1348, alto: 464 } as const;
/** El de móvil va en px y sin estirar: el río baja pegado a la izquierda. */
export const ALTO_MOVIL = 540;

/** Dónde acaba cada brazo, y dónde va su rótulo. */
export const SITIOS = {
  identificadas: { x: 22, y: 252 },
  enJuego: { x: 748, y: 132 },
  retiradas: { x: 748, y: 400 },
  esperan: { x: 1036, y: 132 },
  perdidas: { x: 1036, y: 400 },
} as const;
const CENTRO = 252;
export const BOCA = 264;

/**
 * El rótulo de las presentadas, que va sobre su propia agua. Si no cabe dentro,
 * se aparta hacia el lado del brazo menor, donde los otros ya se han abierto.
 */
export function sitioDePresentadas({ enJuego, esperan, ganadas, perdidas, retiradas }: Brazos): {
  x: number;
  y: number;
} {
  const suyo = esperan + ganadas + perdidas;
  if (suyo >= 40) return { x: 560, y: CENTRO };
  return { x: 650, y: CENTRO + (suyo / 2 + 28) * (retiradas > enJuego ? -1 : 1) };
}

/** Los cinco finales, en el orden en que van apilados en el tronco. */
export interface Brazos {
  enJuego: number;
  esperan: number;
  ganadas: number;
  perdidas: number;
  retiradas: number;
}

const TRONCO = { ancho: 126, movil: 119 } as const;
/** Un hilo que se vea aunque sea una entre quinientas. */
const HILO = 2.5;

/** El ancho de cada brazo en px. Las desiertas van con las perdidas: tampoco llegaron al mar. */
export function brazosDe(embudo: Embudo, lienzo: keyof typeof TRONCO): Brazos {
  const escala = TRONCO[lienzo] / Math.max(1, embudo.identificadas);
  const px = (n: number) => (n > 0 ? Math.max(HILO, n * escala) : 0);
  return {
    enJuego: px(embudo.enJuego),
    esperan: px(embudo.esperan),
    ganadas: px(embudo.ganadas),
    perdidas: px(embudo.perdidas + embudo.desiertas),
    retiradas: px(embudo.retiradas),
  };
}

type Borde = readonly [arriba: number, abajo: number];

/**
 * Una franja de agua de `x0` a `x1` que pasa de unos bordes a otros entre
 * `desde` y `hasta`. Con `punta`, se cierra redondeada en sus últimos px.
 */
function franja(
  [x0, x1]: readonly [number, number],
  de: Borde,
  a: Borde,
  [desde, hasta]: readonly [number, number],
  punta = 0,
): string {
  if (de[1] - de[0] <= 0) return "";
  const arriba: string[] = [];
  const abajo: string[] = [];
  for (let i = 0; i <= 140; i++) {
    const x = x0 + ((x1 - x0) * i) / 140;
    const avance = suave(desde, hasta, x);
    const alto = de[0] + (a[0] - de[0]) * avance;
    const bajo = de[1] + (a[1] - de[1]) * avance;
    const cierre = punta ? Math.sqrt(Math.max(0, 1 - Math.max(0, (x - (x1 - punta)) / punta) ** 2)) : 1;
    const centro = (alto + bajo) / 2;
    const medio = ((bajo - alto) / 2) * cierre;
    arriba.push(punto(x, centro - medio + cierre * (1.6 * Math.sin(x / 23) + 1.1 * Math.sin(x / 11 + 1))));
    abajo.push(punto(x, centro + medio + cierre * (1.6 * Math.sin(x / 27 + 2) + 1.1 * Math.sin(x / 13))));
  }
  return cerrar(arriba, abajo);
}

/** Los trazados del río de escritorio. Un brazo vacío es una cadena vacía. */
export function rioResultados({ enJuego, esperan, ganadas, perdidas, retiradas }: Brazos) {
  const presentadas = esperan + ganadas + perdidas;
  const y0 = CENTRO - (enJuego + presentadas + retiradas) / 2;
  const y1 = y0 + enJuego;
  const y2 = y1 + presentadas;
  const y3 = y2 + retiradas;
  const p0 = CENTRO - presentadas / 2;
  const p1 = p0 + esperan;
  const p2 = p1 + ganadas;
  const p3 = p2 + perdidas;
  const en = (y: number, ancho: number): Borde => [y - ancho / 2, y + ancho / 2];
  const hondo = (px: number): Borde => [Math.min(CENTRO, y0 + px), Math.max(CENTRO, y3 - px)];
  // Al salir del tronco, las presentadas montan sobre sus vecinas: tapan la
  // rendija que dejarían las ondas de cada orilla.
  const monta = (vecina: number) => (presentadas && vecina ? 4 : 0);
  return {
    tronco: franja([-12, 476], [y0, y3], [y0, y3], [0, 1]),
    enJuego: franja([470, 744], [y0, y1], en(SITIOS.enJuego.y, enJuego), [478, 690], 18),
    presentadas: franja([470, 866], [y1 - monta(enJuego), y2 + monta(retiradas)], [p0, p3], [480, 560]),
    retiradas: franja([470, 744], [y2, y3], en(SITIOS.retiradas.y, retiradas), [478, 690]),
    esperan: franja([860, 1032], [p0, p1], en(SITIOS.esperan.y, esperan), [864, 1000], 9),
    ganadas: franja([860, 1250], [p1, p2], en(BOCA, ganadas), [880, 1120]),
    perdidas: franja([860, 1032], [p2, p3], en(SITIOS.perdidas.y, perdidas), [864, 1000]),
    hondo: [
      franja([-12, 476], hondo(16), hondo(30), [120, 476], 150),
      franja([-12, 400], hondo(34), hondo(44), [60, 400], 150),
    ],
  };
}

/** El mar de lo ganado; `hondo` lo aparta de la costa. */
export function marResultados(hondo = 0): string {
  const costa: string[] = [];
  for (let y = -38; y <= LIENZO_RESULTADOS.alto + 8; y += 10) {
    // Se mete donde está el rótulo de las ganadas y se aparta del de las perdidas.
    const x =
      1376 -
      206 * suave(-18, 237, y) +
      46 * suave(290, 400, y) +
      7 * Math.sin((y + 108) / 29) +
      4 * Math.sin((y + 108) / 12 + 1);
    costa.push(punto(x + hondo, y));
  }
  return `M${costa.join("L")}L1372 ${LIENZO_RESULTADOS.alto + 8}L1372 -38Z`;
}

/* ── En móvil el río baja ─────────────────────────────────────────── */

const IZQUIERDA = 22;
/** Dónde acaban los brazos de móvil; su rótulo empieza después. */
const PUNTA = 206;
export const ROTULO_MOVIL_X = PUNTA + 16;
export const SITIOS_MOVIL = { enJuego: 138, retiradas: 208, presentadas: 268, esperan: 328, perdidas: 392 } as const;

const tubo = (x0: number, ancho: number, y0: number, y1: number) =>
  ancho <= 0 ? "" : `M${punto(x0, y0)}L${punto(x0 + ancho, y0)}L${punto(x0 + ancho, y1)}L${punto(x0, y1)}Z`;

/** Un brazo que baja por `x0` y gira a la derecha a la altura `y`. */
function recodo(x0: number, ancho: number, y0: number, y: number, fin: number): string {
  if (ancho <= 0) return "";
  const xa = x0 - 1.4;
  const xb = x0 + ancho;
  const alto = y - ancho / 2;
  const bajo = y + ancho / 2;
  return (
    `M${punto(xa, y0)}L${punto(xb, y0)}L${punto(xb, alto - 26)}Q${punto(xb, alto)} ${punto(xb + 26, alto)}` +
    `L${punto(PUNTA - fin, alto)}Q${punto(PUNTA, alto)} ${punto(PUNTA, y)}` +
    `Q${punto(PUNTA, bajo)} ${punto(PUNTA - fin, bajo)}L${punto(xa + 34, bajo)}Q${punto(xa, bajo)} ${punto(xa, bajo - 34)}Z`
  );
}

export function rioResultadosMovil({ enJuego, esperan, ganadas, perdidas, retiradas }: Brazos) {
  const presentadas = esperan + ganadas + perdidas;
  const conRetiradas = presentadas + retiradas;
  return {
    /** Hasta dónde llega el agua de las presentadas, para poner al lado su rótulo. */
    orilla: IZQUIERDA + presentadas,
    tronco: tubo(IZQUIERDA, conRetiradas + enJuego, -8, 92),
    presentadas: tubo(IZQUIERDA, presentadas, 88, 290),
    ganadas: tubo(IZQUIERDA, ganadas, 286, 470),
    enJuego: recodo(IZQUIERDA + conRetiradas, enJuego, 88, SITIOS_MOVIL.enJuego, 10),
    retiradas: recodo(IZQUIERDA + presentadas, retiradas, 88, SITIOS_MOVIL.retiradas, 2),
    esperan: recodo(IZQUIERDA + ganadas + perdidas, esperan, 286, SITIOS_MOVIL.esperan, 8),
    perdidas: recodo(IZQUIERDA + ganadas, perdidas, 286, SITIOS_MOVIL.perdidas, 2),
  };
}

export function marResultadosMovil(hondo = 0): string {
  const costa: string[] = [];
  for (let x = -6; x <= 2400; x += 6) {
    costa.push(punto(x, 452 + hondo + 6 * Math.sin(x / 31) + 4 * Math.sin(x / 13 + 1) + 14 * suave(120, 390, x)));
  }
  return `M${costa.join("L")}L2400 ${ALTO_MOVIL + 20}L-6 ${ALTO_MOVIL + 20}Z`;
}
