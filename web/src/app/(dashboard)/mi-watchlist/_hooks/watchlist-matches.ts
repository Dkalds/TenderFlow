/**
 * Coincidencias de las reglas: qué reglas se consultan, cómo se combinan sin
 * repetir licitaciones y cómo se lee un conteo que viene saturado.
 *
 * Es el asunto que `use-watchlist-rules.ts` tenía pegado al de traducir el
 * formulario sin compartir nada con él: aquí no hay formulario, solo el
 * resultado que devuelve el servidor.
 */

import { plazoVisual } from "@/components/pursuits/pursuit-presenters";
import { estaCerrada } from "@/lib/estados";
import { daysLeft } from "@/lib/utils";
import type { ApiRule, MatchItem } from "./watchlist-rule-types";

/**
 * Techo del conteo que devuelve el listado (`match_count`), en espejo de
 * `MATCH_COUNT_CAP` en `db/repositories/watchlist_rules.py`. El backend cuenta
 * sobre un subselect con `LIMIT` para no barrer 1,6M filas por regla, así que
 * al llegar al tope el número solo significa «al menos tantas».
 */
export const MATCH_COUNT_CAP = 1000;

/** Texto del badge: «999+» cuando el conteo viene saturado. */
export function formatMatchCount(count: number): string {
  return count >= MATCH_COUNT_CAP ? "999+" : String(count);
}

/** Una coincidencia y los ids de las reglas activas que la trajeron. */
export type ResultadoCombinado = MatchItem & {
  reglas: number[];
  /** Estuvo apartada hasta este día. */
  deVueltaDesde?: string | null;
};

/**
 * Une las coincidencias de todas las reglas activas sin repetir licitaciones.
 *
 * Dos reglas del mismo usuario suelen solapar («SAP» y «SAP Madrid»); sin
 * deduplicar, el listado enseñaría la misma licitación tantas veces como reglas
 * la capturen. Se prefiere `id_externo`; si falta se cae al título y, en última
 * instancia, al objeto serializado, para no fusionar dos cosas distintas.
 *
 * `reglaIds[i]` es la regla que devolvió `perRule[i]`: cada resultado guarda
 * todas las que lo trajeron.
 */
export function dedupeMatches(perRule: MatchItem[][], reglaIds: readonly number[] = []): ResultadoCombinado[] {
  const seen = new Map<string, ResultadoCombinado>();
  perRule.forEach((items, i) => {
    const regla = reglaIds[i];
    for (const item of items) {
      const key = item.id_externo ?? item.titulo ?? JSON.stringify(item);
      const visto = seen.get(key) ?? { ...item, reglas: [] };
      if (regla !== undefined) visto.reglas.push(regla);
      seen.set(key, visto);
    }
  });
  return Array.from(seen.values());
}

const DIAS_NUEVA = 7;

/** ¿Es de esta semana? */
export function esReciente(fecha: string | null | undefined, ahora: number = Date.now()): boolean {
  const dias = daysLeft(fecha, ahora);
  return dias !== null && dias > -DIAS_NUEVA;
}

type Fechas = Pick<MatchItem, "fecha_publicacion" | "primera_extraccion">;

/** Se publicó antes, pero la tenemos desde esta semana, que es cuando sale su aviso. */
export function llegoTarde(r: Fechas, ahora?: number): boolean {
  return !esReciente(r.fecha_publicacion, ahora) && esReciente(r.primera_extraccion, ahora);
}

/** Nueva para quien vigila: publicada esta semana, o llegada esta semana. */
export function esNueva(r: Fechas, ahora?: number): boolean {
  return esReciente(r.fecha_publicacion, ahora) || llegoTarde(r, ahora);
}

/**
 * Un sistema dinámico en el que aún se entra no ha vencido ni está cerrado, aunque conste
 * adjudicado o haya pasado su plazo, que es el de la primera fase: va como una abierta sin fecha.
 */
export function comoAbierta<
  F extends { fecha_limite?: string | null; estado?: string | null; admite_empresas?: boolean },
>(fila: F): F {
  if (!fila.admite_empresas) return fila;
  const pasado = plazoVisual(fila.fecha_limite)?.banda === "pasado";
  return { ...fila, estado: null, fecha_limite: pasado ? null : fila.fecha_limite };
}

/**
 * Orden por plazo: primero lo que vence antes, después lo que no publica fecha
 * límite, luego lo vencido, con lo más reciente delante, y al final lo que se
 * cerró o anuló aunque su plazo siga corriendo (los dos últimos, en Favoritos).
 */
export function porPlazo(
  a: { fecha_limite?: string | null; estado?: string | null },
  b: { fecha_limite?: string | null; estado?: string | null },
  ahora: number = Date.now(),
): number {
  const [da, db] = [daysLeft(a.fecha_limite, ahora), daysLeft(b.fecha_limite, ahora)];
  const grupo = (dias: number | null, estado?: string | null) =>
    dias !== null && dias < 0 ? 2 : estaCerrada(estado) ? 3 : dias === null ? 1 : 0;
  const [ga, gb] = [grupo(da, a.estado), grupo(db, b.estado)];
  if (ga !== gb) return ga - gb;
  // Sin fecha, o ya cerrada: la fecha no ordena y se queda como venía.
  if (ga === 3 || da === null || db === null) return 0;
  return da >= 0 ? da - db : db - da;
}

/** Lo último delante, por la fecha que manda en su fila: la de llegada si llegó tarde. Sin ninguna, al final. */
export function porReciente(a: Fechas, b: Fechas, ahora?: number): number {
  const fecha = (r: Fechas) => (llegoTarde(r, ahora) ? r.primera_extraccion : r.fecha_publicacion) ?? "";
  return fecha(b).localeCompare(fecha(a));
}

/** Reglas activas — las únicas cuyas coincidencias se piden al servidor. */
export function activeRulesOf(rules: ApiRule[] | undefined): ApiRule[] {
  return (rules ?? []).filter((r) => r.active);
}
