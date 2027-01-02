/**
 * Helpers for click-to-filter (cross-filter) interactions on Recharts charts,
 * y la mediana que parte en cuadrantes los dos mapas de burbujas.
 */

/** La mediana de los puntos dibujados; `null` con menos de dos. */
export function mediana(valores: number[]): number | null {
  if (valores.length < 2) return null;
  const ordenados = [...valores].sort((a, b) => a - b);
  const mitad = Math.floor(ordenados.length / 2);
  return ordenados.length % 2 === 0 ? (ordenados[mitad - 1] + ordenados[mitad]) / 2 : ordenados[mitad];
}

/**
 * Extract a string field from a Recharts click-handler argument.
 * Recharts may pass the datum directly or wrapped as `{ payload: datum }`.
 */
export function chartClickField(arg: unknown, field: string): string | undefined {
  if (arg && typeof arg === "object") {
    const o = arg as Record<string, unknown>;
    const payload = o.payload as Record<string, unknown> | undefined;
    const value = payload?.[field] ?? o[field];
    return typeof value === "string" ? value : undefined;
  }
  return undefined;
}
