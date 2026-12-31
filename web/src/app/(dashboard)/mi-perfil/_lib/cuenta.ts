/** Qué dice la cabecera de Mi cuenta. */
import type { SessionsResult } from "@/lib/api-types";
import { formatRelativeTime } from "@/lib/utils";
import { dispositivo } from "./dispositivo";

export type Sesion = NonNullable<SessionsResult["items"]>[number];

const DIAS_OLVIDADA = 14;

/** Otra sesión que lleva dos semanas o más sin usarse; de varias, la más vieja. */
export function sesionOlvidada(sesiones: readonly Sesion[], ahora = Date.now()): Sesion | undefined {
  const uso = (sesion: Sesion) => Date.parse(sesion.last_seen_at ?? "");
  return sesiones
    .filter((sesion) => !sesion.actual && ahora - uso(sesion) >= DIAS_OLVIDADA * 86_400_000)
    .sort((a, b) => uso(a) - uso(b))[0];
}

/** Sin `sesiones` (cargando o con error) no afirma nada de ellas. */
export function fraseDeCuenta(
  segundoPaso: boolean,
  sesiones: readonly Sesion[] | undefined,
): { primera: string; segunda: string | null } {
  const olvidada = sesiones && sesionOlvidada(sesiones);
  if (!segundoPaso) {
    return {
      primera: "Falta el segundo paso.",
      segunda: olvidada ? "Y hay una sesión olvidada." : sesiones ? "Lo demás está en orden." : null,
    };
  }
  if (olvidada) {
    return {
      primera: "Hay una sesión olvidada.",
      segunda: `${dispositivo(olvidada.user_agent)}, ${formatRelativeTime(olvidada.last_seen_at)}.`,
    };
  }
  return sesiones
    ? { primera: "Todo en orden.", segunda: "Segundo paso activado, sin sesiones olvidadas." }
    : { primera: "Segundo paso activado.", segunda: null };
}
