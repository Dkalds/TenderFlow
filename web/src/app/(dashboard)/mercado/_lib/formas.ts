/** La geometría de los dibujos de Mercado. */
import { suma } from "./cifras";

type Punto = readonly [x: number, y: number];

/** Una curva que pasa por todos los puntos sin inventar picos entre dos (Hermite monótona). */
export function curva(puntos: readonly Punto[]): string {
  const tramos = puntos.slice(1).map(([x, y], i) => (y - puntos[i][1]) / (x - puntos[i][0]));
  const pendientes = puntos.map((_, i) => {
    const antes = tramos[i - 1] ?? tramos[i];
    const despues = tramos[i] ?? antes;
    return antes * despues <= 0 ? 0 : (2 * antes * despues) / (antes + despues);
  });
  const n = (v: number) => v.toFixed(1);
  return puntos
    .map(([x, y], i) => {
      if (i === 0) return `M${n(x)} ${n(y)}`;
      const [xa, ya] = puntos[i - 1];
      const h = (x - xa) / 3;
      return `C${n(xa + h)} ${n(ya + pendientes[i - 1] * h)} ${n(x - h)} ${n(y - pendientes[i] * h)} ${n(x)} ${n(y)}`;
    })
    .join("");
}

/** A qué mes lleva una tecla en un dibujo que se recorre con las flechas; `null`, a ninguno. */
export function mesDeTecla(tecla: string, mes: number, ultimo: number): number | null {
  const destino: Record<string, number> = { ArrowLeft: mes - 1, ArrowRight: mes + 1, Home: 0, End: ultimo };
  return tecla in destino ? Math.min(ultimo, Math.max(0, destino[tecla])) : null;
}

/**
 * Cortes naturales: reparte valores ordenados, sin repetir, en `k` grupos de parecidos en
 * vez de a partes iguales. Con cuantiles, dos comunidades casi idénticas caían en colores
 * distintos.
 */
export function agrupar(valores: readonly number[], k: number): number[][] {
  const dispersion = (grupo: readonly number[]) => {
    const media = suma(grupo) / grupo.length;
    return suma(grupo.map((v) => (v - media) ** 2));
  };
  const mejor = (resto: readonly number[], q: number): { coste: number; grupos: number[][] } => {
    if (q <= 1) return { coste: dispersion(resto), grupos: [[...resto]] };
    let ganador = { coste: Infinity, grupos: [[...resto]] };
    for (let corte = 1; corte <= resto.length - q + 1; corte++) {
      const primero = resto.slice(0, corte);
      const siguientes = mejor(resto.slice(corte), q - 1);
      const coste = dispersion(primero) + siguientes.coste;
      if (coste < ganador.coste) ganador = { coste, grupos: [primero, ...siguientes.grupos] };
    }
    return ganador;
  };
  return valores.length === 0 ? [] : mejor(valores, Math.min(k, valores.length)).grupos;
}
