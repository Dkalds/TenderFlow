/**
 * Qué enseña Licitaciones (`/detalle`): lo que se puede licitar hoy, que es lo de entrada,
 * lo que ya no, o las dos cosas. Lo dice la URL. Aquí, sin React, porque la pantalla y los
 * enlaces que llevan a ella tienen que entender lo mismo.
 */
import { estaCerrada } from "@/lib/estados";
import { diaISO } from "@/lib/utils";

export const PLAZOS = ["abiertas", "cerradas", "todas"] as const;
export type Plazo = (typeof PLAZOS)[number];

const yaPaso = (dia: string | null | undefined): boolean =>
  dia != null && /^\d{4}-\d{2}-\d{2}$/.test(dia) && dia < diaISO();

/**
 * El plazo que pide la URL. Si no lo dice, se deduce: un estado cerrado o un cierre que ya
 * pasó no existen entre las abiertas, y la pantalla saldría vacía. `historico=1`, sin
 * `solo_abiertas`, es como lo decían los enlaces de antes.
 */
export function plazoDe(leer: (param: string) => string | null | undefined): Plazo {
  const dicho = PLAZOS.find((plazo) => plazo === leer("plazo"));
  if (dicho) return dicho;
  const conCerradas =
    (leer("historico") === "1" && leer("solo_abiertas") !== "true") ||
    (leer("estado") ?? "").split(",").some(estaCerrada) ||
    yaPaso(leer("cierre_hasta"));
  return conCerradas ? "todas" : "abiertas";
}

/** Abiertas y cerradas, con estos filtros. */
export const hrefTodas = (comunes: Readonly<Record<string, string>>): string =>
  `/detalle?${new URLSearchParams({ ...comunes, plazo: "todas" })}`;

/** Solo las abiertas: de estos filtros, sin los que no cumple ninguna. */
export function hrefAbiertas(comunes: Readonly<Record<string, string>>): string {
  const { estado, cierre_hasta: hasta, ...resto } = comunes;
  const estados = (estado ?? "").split(",").filter((codigo) => codigo && !estaCerrada(codigo));
  const query = new URLSearchParams({
    ...resto,
    ...(estados.length && { estado: estados.join(",") }),
    ...(hasta && !yaPaso(hasta) && { cierre_hasta: hasta }),
  }).toString();
  return query ? `/detalle?${query}` : "/detalle";
}
