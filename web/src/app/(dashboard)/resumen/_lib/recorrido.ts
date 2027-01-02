/** La curva de un día como una fila de sitios, y cómo se reparten sus puntos en ella. */

/** De sitio a sitio, en píxeles de recorrido. */
export const PASO = 4;
/** Un hueco más corto dejaría dos puntos sueltos entre rótulos. */
const TRAMO_MIN = 44;

/** La curva como una fila de puntos cada `PASO` píxeles de recorrido. */
export function recorrer(plana: readonly number[], ex: number, ey: number): [number, number][] {
  const puntos: [number, number][] = [];
  let resto = 0;
  for (let i = 0; i + 3 < plana.length; i += 2) {
    const [ax, ay, bx, by] = [plana[i] * ex, plana[i + 1] * ey, plana[i + 2] * ex, plana[i + 3] * ey];
    const largo = Math.hypot(bx - ax, by - ay);
    for (let s = resto; s < largo; s += PASO) puntos.push([ax + ((bx - ax) * s) / largo, ay + ((by - ay) * s) / largo]);
    resto = (((resto - largo) % PASO) + PASO) % PASO;
  }
  return puntos;
}

/** Qué tramos de la curva quedan libres, sin contar los que no dan para una fila. */
export function tramosLibres(libres: readonly boolean[]): boolean[] {
  const utiles = libres.map(() => false);
  for (let i = 0, desde = 0; i <= libres.length; i++) {
    if (libres[i]) continue;
    if ((i - desde) * PASO >= TRAMO_MIN) utiles.fill(true, desde, i);
    desde = i + 1;
  }
  return utiles;
}

/** Los `n` sitios libres más cercanos a `centro`, a `cada` píxeles, o `null` si no caben. */
export function repartir(libres: readonly boolean[], centro: number, cada: number, n: number): number[] | null {
  const paso = cada / PASO;
  const sitios: number[] = [];
  for (let k = 0; sitios.length < n; k++) {
    const [arriba, abajo] = [Math.round(centro - k * paso), Math.round(centro + k * paso)];
    if (arriba < 0 && abajo >= libres.length) return null;
    if (libres[arriba]) sitios.push(arriba);
    if (k > 0 && sitios.length < n && libres[abajo]) sitios.push(abajo);
  }
  return sitios;
}
