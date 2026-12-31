/**
 * La geometría del río de la ficha: el mismo cauce para las cinco vistas, con el
 * ancho que diga cada una.
 *
 * Cada vista da su medio ancho en función de `x` y aquí se muestrea en un
 * `Perfil`: como todos miden lo mismo, pasar de una vista a otra es ir de unos
 * números a otros. El meandro y las ondas son dibujo, fijos y pequeños.
 */
import { cerrar, punto, suave } from "../../_lib/rio";

/** El lienzo; el SVG se estira, así que lo de encima se coloca en %. */
export const LIENZO = { ancho: 1348, alto: 386 } as const;
/** Un hilo de agua aunque no haya dato: el cauce no se corta. */
export const HILO = 7;

const DESDE = -12;
const PASO = 6;
const MUESTRAS = (LIENZO.ancho + 24) / PASO + 1;

/** El medio ancho del cauce en cada muestra, de izquierda a derecha. */
export type Perfil = readonly number[];

export const enX = (x: number) => `${((x / LIENZO.ancho) * 100).toFixed(2)}%`;
export const enY = (y: number) => `${((y / LIENZO.alto) * 100).toFixed(2)}%`;

/** El centro del cauce en `x`. */
export function eje(x: number): number {
  return 266 + 7 * Math.sin(x / 190 + 0.6);
}

export function perfilDe(medio: (x: number) => number): Perfil {
  return Array.from({ length: MUESTRAS }, (_, i) => Math.max(HILO, medio(DESDE + i * PASO)));
}

/** Una capa de agua: `hondo` px más adentro que la orilla. Donde no llega, se cierra sola. */
export function cauce(perfil: Perfil, hondo = 0): string {
  const arriba: string[] = [];
  const abajo: string[] = [];
  perfil.forEach((ancho, i) => {
    const x = DESDE + i * PASO;
    const medio = Math.max(0, ancho - hondo);
    arriba.push(punto(x, eje(x) - medio * (1 + 0.07 * Math.sin(x / 39) + 0.04 * Math.sin(x / 17 + 1))));
    abajo.push(punto(x, eje(x) + medio * (1 + 0.06 * Math.sin(x / 33 + 2) + 0.05 * Math.sin(x / 15))));
  });
  return cerrar(arriba, abajo);
}

/** Una curva de nivel del terreno, a `lejos` px de la orilla. */
export function terreno(perfil: Perfil, lejos: number): string {
  const arriba: string[] = [];
  const abajo: string[] = [];
  perfil.forEach((ancho, i) => {
    // Lejos de la orilla sobra detalle: una de cada dos muestras.
    if (i % 2) return;
    const x = DESDE + i * PASO;
    arriba.push(punto(x, eje(x) - ancho - lejos));
    abajo.push(punto(x, eje(x) + ancho + lejos));
  });
  return cerrar(arriba, abajo);
}

/** En móvil el río baja: cada fila de la vista es un tramo de este ancho. */
export const ANCHO_MOVIL = 112;

/**
 * El tramo de una fila en móvil, de arriba abajo. Entra y sale con la media
 * entre su ancho y el de la vecina, para que las filas casen.
 */
export function tramoVertical(anchos: readonly number[], i: number, alto: number, hondo = 0): string {
  const suyo = anchos[i];
  const entra = ((anchos[i - 1] ?? suyo) + suyo) / 2;
  const sale = ((anchos[i + 1] ?? suyo) + suyo) / 2;
  const izquierda: string[] = [];
  const derecha: string[] = [];
  for (let paso = 0; paso <= 12; paso++) {
    const y = (alto * paso) / 12;
    const medio =
      y < alto / 2 ? entra + (suyo - entra) * suave(0, alto / 2, y) : suyo + (sale - suyo) * suave(alto / 2, alto, y);
    const agua = Math.max(0, medio - hondo);
    izquierda.push(punto(ANCHO_MOVIL / 2 - agua, y));
    derecha.push(punto(ANCHO_MOVIL / 2 + agua, y));
  }
  return cerrar(izquierda, derecha);
}
