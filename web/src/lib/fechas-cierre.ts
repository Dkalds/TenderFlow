/**
 * Cuándo se presentó y cuándo se resolvió de verdad una oportunidad.
 *
 * Dirección cuenta los resultados por su fecha de cierre, y el cierre se sellaba
 * con el momento en que alguien lo registraba: una adjudicación de junio
 * apuntada en septiembre contaba en el tercer trimestre, y el ciclo salía tres
 * meses más largo. Aquí se proponen las dos fechas con lo que ya se sabe, la
 * persona las corrige si hace falta y el backend las valida otra vez.
 *
 * Los días son los de Madrid (`diaISO`), igual que en `services/pursuits_reglas.py`.
 */
import type { Pursuit, UpdatePursuitInput } from "@/hooks/use-pursuits";
import { diaISO } from "@/lib/utils";

export interface FechasCierre {
  /** `AAAA-MM-DD`, o vacío si todavía no se ha presentado. */
  presentacion: string;
  cierre: string;
}

type Oportunidad = Pick<Pursuit, "submitted_at" | "closed_at" | "tender_deadline" | "adjudicacion">;

const diaDe = (instante: string | null | undefined): string => (instante ? diaISO(new Date(instante)) : "");

/** Las fechas guardadas, para corregirlas después de cerrar. */
export function fechasGuardadas(pursuit: Oportunidad): FechasCierre {
  return { presentacion: diaDe(pursuit.submitted_at), cierre: diaDe(pursuit.closed_at) };
}

/**
 * Las fechas con las que se abre el cierre: la adjudicación publicada, u hoy.
 *
 * Si la presentación consta después de la adjudicación es que se apuntó tarde:
 * se propone el último día del plazo, porque después no se pudo presentar.
 */
export function fechasPropuestas(pursuit: Oportunidad, hoy: string = diaISO()): FechasCierre {
  const cierre = pursuit.adjudicacion?.fecha_adjudicacion ?? hoy;
  const { presentacion } = fechasGuardadas(pursuit);
  const plazo = pursuit.tender_deadline?.slice(0, 10);
  return { cierre, presentacion: presentacion > cierre && plazo && plazo <= cierre ? plazo : presentacion };
}

/**
 * Por qué no valen, o `null`. Repite la regla del backend para avisar antes.
 * Vaciar una presentación que ya constaba no la borra: se dice, en vez de
 * conservarla a escondidas.
 */
export function errorDeFechas(
  { presentacion, cierre }: FechasCierre,
  guardadas: FechasCierre,
  hoy: string = diaISO(),
): string | null {
  if (guardadas.presentacion && !presentacion) return "Pon la fecha en que se presentó.";
  if (!cierre) return "Pon la fecha en que se resolvió.";
  if (cierre > hoy || presentacion > hoy) return "La fecha no puede ser futura.";
  if (presentacion && cierre < presentacion) {
    return "Se resolvió antes de presentarla: corrige una de las dos fechas.";
  }
  return null;
}

/**
 * Lo que viaja en el PATCH: solo lo que difiere de lo que el backend pondría
 * solo (`base`), para que un cierre de hoy no anote una corrección que no hubo.
 */
export function cambiosDeFechas(
  fechas: FechasCierre,
  base: FechasCierre,
): Pick<UpdatePursuitInput, "fecha_presentacion" | "fecha_cierre"> {
  return {
    ...(fechas.presentacion && fechas.presentacion !== base.presentacion
      ? { fecha_presentacion: fechas.presentacion }
      : {}),
    ...(fechas.cierre && fechas.cierre !== base.cierre ? { fecha_cierre: fechas.cierre } : {}),
  };
}
