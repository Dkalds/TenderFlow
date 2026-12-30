/**
 * La parte pura de la cola de cierre (`cola-cierre.tsx`): qué expedientes
 * entran en la ventana, qué se dice de su plazo y cuántas filas caben. Sin
 * React, para probarla sin montar la tarjeta.
 */

import { tieneHora } from "@/components/pursuits/pursuit-presenters";
import type { LicitacionSummary } from "@/lib/api-types";
import { daysLeft } from "@/lib/utils";

/** Filas mínimas: las que se ven en un teléfono, donde la tarjeta no se estira. */
export const VISIBLES = 4;

/** Alto de una fila (`h-10`). La cuenta de las que caben se hace con él. */
export const ALTO_FILA_PX = 40;

/** Cuántas filas enteras caben en `altoPx`, nunca menos de `minimo`. */
export function filasQueCaben(altoPx: number, minimo = VISIBLES): number {
  return Math.max(minimo, Math.floor(altoPx / ALTO_FILA_PX));
}

const HORA_MS = 3_600_000;

/** La ventana de la cola, en horas: el ancho entero del reloj. */
export const VENTANA_HORAS = 48;

/** Cómo se nombra cada día de la ventana, contado en Madrid desde hoy. */
const DIAS = ["hoy", "mañana", "pasado mañana"] as const;

export interface PlazoCierre {
  /** Días de calendario hasta el cierre: 0 es hoy. */
  dias: number;
  /** Horas completas que quedan, o `null` si el órgano no publicó la hora. */
  horas: number | null;
}

export interface FilaCierre extends PlazoCierre {
  id: string;
  titulo: string;
  organo: string;
  importe: number | null;
}

/**
 * El plazo de `limite` si cae en la ventana, o `null` si ya cerró, si cierra más
 * tarde o si la fecha no se puede leer. Es la regla con la que cuenta
 * `vencen_48h` (`db/repositories/aggregates/overview.py`): con hora, por el
 * instante; sin ella, por el día español, de hoy a pasado mañana.
 */
export function plazoEnVentana(limite: string | null | undefined, ahora: number): PlazoCierre | null {
  if (!limite) return null;
  const conHora = tieneHora(limite);
  const dias = daysLeft(conHora ? limite : limite.slice(0, 10), ahora);
  if (dias === null) return null;
  if (!conHora) return dias >= 0 && dias < DIAS.length ? { dias, horas: null } : null;
  const queda = Date.parse(limite) - ahora;
  // Hacia abajo: es un plazo que se agota, y redondear hacia arriba regala tiempo.
  return queda > 0 && queda <= VENTANA_HORAS * HORA_MS ? { dias, horas: Math.floor(queda / HORA_MS) } : null;
}

/** «5 h», «menos de 1 h» o, sin hora publicada, el día. */
export function textoPlazo({ dias, horas }: PlazoCierre): string {
  if (horas === null) return DIAS[dias] ?? "";
  return horas === 0 ? "menos de 1 h" : `${horas} h`;
}

/**
 * Los expedientes de la ventana, el que antes cierra primero. Lo que no trae
 * hora va detrás de lo que sí, dentro de su día: puede admitir oferta hasta el
 * final. La petición corta por día, así que aquí se quita lo que sobra.
 */
export function cierresEnVentana(items: LicitacionSummary[], ahora: number): FilaCierre[] {
  return items
    .flatMap((item) => {
      const plazo = plazoEnVentana(item.fecha_limite, ahora);
      if (!plazo) return [];
      return {
        id: item.id_externo,
        titulo: item.titulo ?? item.id_externo,
        organo: item.organo_contratacion ?? "—",
        importe: item.importe ?? null,
        ...plazo,
      };
    })
    .sort((a, b) => a.dias - b.dias || (a.horas ?? VENTANA_HORAS + 1) - (b.horas ?? VENTANA_HORAS + 1));
}

/**
 * Los cierres sin hora publicada, en una frase: el reloj no puede darles un
 * punto. `null` si todos la traen; con «más» si hay otros en el reloj.
 */
export function fraseSinHora(cierres: readonly PlazoCierre[]): string | null {
  const mas = cierres.some((cierre) => cierre.horas !== null) ? " más" : "";
  const partes = DIAS.map((dia, dias) => ({
    dia,
    n: cierres.filter((cierre) => cierre.horas === null && cierre.dias === dias).length,
  }))
    .filter(({ n }) => n > 0)
    .map(({ dia, n }, indice) => `${n}${indice === 0 ? mas : ""} ${dia}`);
  return partes.length > 0 ? `${new Intl.ListFormat("es").format(partes)}, sin hora publicada` : null;
}
