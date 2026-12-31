/**
 * F4.4 — cómo se dice la fecha prevista de adjudicación sin prometerla.
 *
 * El backend manda `expected_award` con su `metodo`, el intervalo p25–p75 y la
 * `n` que lo sostiene, o `null` cuando el órgano no llega al mínimo de
 * adjudicaciones (o falta la fecha límite). Las reglas de presentación viven
 * aquí, fuera del componente, para que la ficha y el tablero digan lo mismo
 * (ADR-014): una **estimación** se presenta como intervalo con su base; sólo
 * un **hito** publicado se presenta como fecha. El texto largo de la ficha está
 * en `adjudicacion-explicada.ts`.
 */
import type { Schemas } from "@/lib/api-types";
import { formatMonth } from "@/lib/utils";

export type AdjudicacionPrevista = Schemas["ExpectedAward"];

const MES = new Intl.DateTimeFormat("es-ES", { day: "numeric", month: "short", year: "numeric" });

/** `YYYY-MM-DD` → «3 nov 2026». Sin zona: la fecha es de calendario. */
export function fechaCorta(iso: string): string {
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  if (!y || !m || !d) return iso;
  return MES.format(new Date(Date.UTC(y, m - 1, d, 12)));
}

/**
 * La misma fecha en la línea de una tarjeta: el hito con su día y la estimación
 * como intervalo, por meses porque los días no caben ni son esa precisión. La
 * base (`n`, la mediana) no cabe: la dice la ficha.
 */
export function adjudicacionEnLinea(prevista: AdjudicacionPrevista): string {
  if (prevista.metodo === "hito") return `Adjudicación el ${fechaCorta(prevista.fecha)}`;
  const desde = prevista.p25.slice(0, 7);
  const hasta = prevista.p75.slice(0, 7);
  if (desde === hasta) return `Adjudicación prevista en ${formatMonth(hasta, true)}`;
  const mismoAno = desde.slice(0, 4) === hasta.slice(0, 4);
  return `Adjudicación prevista entre ${formatMonth(desde, !mismoAno)} y ${formatMonth(hasta, true)}`;
}
