import type { Rumbo } from "./carta";

/** Una curva `x, y, x, y…` como trazo de SVG, estirada a la pantalla. */
export function trazo(xy: readonly number[], ex: number, ey: number): string {
  let d = "";
  for (let i = 0; i < xy.length; i += 2) {
    d += `${i ? "L" : "M"}${(xy[i] * ex).toFixed(1)} ${(xy[i + 1] * ey).toFixed(1)}`;
  }
  return d;
}

/** La franja de mar entre dos curvas: una de ida y la otra de vuelta. */
export function franja(a: readonly number[], b: readonly number[], ex: number, ey: number): string {
  const vuelta: number[] = [];
  for (let i = b.length - 2; i >= 0; i -= 2) vuelta.push(b[i], b[i + 1]);
  return `${trazo(a, ex, ey)}L${trazo(vuelta, ex, ey).slice(1)}Z`;
}

/** Un punto por licitación en un solo trazo: un segmento de nada con la punta redonda. */
export function enPuntos(xy: readonly number[]): string {
  let d = "";
  for (let i = 0; i < xy.length; i += 2) d += `M${xy[i]} ${xy[i + 1]}h.01`;
  return d;
}

/** La recta de hoy a una marca con una raya por cada día que se cruza. */
export function regla({ desde: [ax, ay], hasta: [bx, by] }: Rumbo, dias: number): string {
  const largo = Math.hypot(bx - ax, by - ay);
  const [nx, ny] = [(-(by - ay) / largo) * 5, ((bx - ax) / largo) * 5];
  let d = `M${ax} ${ay}L${bx} ${by}`;
  for (let i = 1; i < dias; i++) {
    const [x, y] = [ax + ((bx - ax) * i) / dias, ay + ((by - ay) * i) / dias];
    d += `M${(x - nx).toFixed(1)} ${(y - ny).toFixed(1)}L${(x + nx).toFixed(1)} ${(y + ny).toFixed(1)}`;
  }
  return d;
}
