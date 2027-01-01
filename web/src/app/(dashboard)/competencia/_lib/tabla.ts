/** El orden de la tabla de empresas, sin React. */

import type { Empresa } from "./preguntas";
import { bajaDe } from "./resumen-empresa";

export type Columna = "nombre" | "importe" | "count" | "cambio" | "baja" | "ultima";

/** Contratos de más o de menos que en el periodo anterior; `null` si no hay con qué comparar. */
export const cambioDe = (e: Empresa): number | null => (e.anterior ? e.count - e.anterior.count : null);

const VALOR: Record<Columna, (e: Empresa) => string | number | null | undefined> = {
  nombre: (e) => e.corto,
  importe: (e) => e.importe,
  count: (e) => e.count,
  cambio: cambioDe,
  baja: bajaDe,
  ultima: (e) => e.ultima,
};

/** Un nombre se ordena primero de la A a la Z; una cifra o una fecha, de más a menos. */
export const primerSentido = (columna: Columna): "asc" | "desc" => (columna === "nombre" ? "asc" : "desc");

/** Las que no tienen el dato van al final en los dos sentidos. */
export function ordenar(empresas: readonly Empresa[], columna: Columna, sentido: "asc" | "desc"): Empresa[] {
  const valor = VALOR[columna];
  const mul = sentido === "asc" ? 1 : -1;
  return [...empresas].sort((a, b) => {
    const [x, y] = [valor(a) ?? null, valor(b) ?? null];
    if (x === null || y === null) return x === y ? a.puesto - b.puesto : x === null ? 1 : -1;
    const orden = typeof x === "string" ? x.localeCompare(String(y), "es") : x - Number(y);
    return mul * orden || a.puesto - b.puesto;
  });
}
