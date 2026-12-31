/**
 * Vocabulario de la tabla «Últimas publicaciones» y sus derivaciones puras.
 *
 * Nada de esto agrega: ordena las filas que ya vinieron de
 * `/analytics/resumen/timeline`, traduce el importe de **una** fila a un ancho
 * de barra y nombra su fecha. Los totales y el tope los declara el endpoint
 * (ADR-014).
 */

import { type PlazoVisual, plazoVisual } from "@/components/pursuits/pursuit-presenters";
import { estaCerrada } from "@/lib/estados";
import { fuenteOrigen } from "@/lib/fuentes";
import { daysLeft, EMPTY, formatFechaExpediente, formatHoraMinuto, tieneHora, ZONA_ES } from "@/lib/utils";
import type { TimelineItem } from "./types";

export type DireccionOrden = "asc" | "desc";

/**
 * Anchos como clases y no como `style`: `style-src` no lleva `'unsafe-inline'`
 * (C2.8, scripts/check_inline_styles.py). Cadenas literales, para
 * que el JIT de Tailwind las vea.
 */
export const COLUMNAS: {
  key: keyof TimelineItem;
  label: string;
  ancho?: string;
  align?: "right";
}[] = [
  { key: "titulo", label: "Título" },
  { key: "organo_contratacion", label: "Órgano", ancho: "w-[160px]" },
  { key: "ccaa", label: "CCAA", ancho: "w-[104px]" },
  { key: "tipo_contrato", label: "Tipo", ancho: "w-[96px]" },
  { key: "importe", label: "Importe", ancho: "w-[176px]", align: "right" },
  { key: "fecha_publicacion", label: "Fecha", ancho: "w-[92px]" },
  { key: "fecha_limite", label: "Cierra", ancho: "w-[152px]" },
  { key: "fuente", label: "Origen", ancho: "w-[80px]" },
];

/** El plazo, si aún se puede presentar oferta: ni resuelta ni con la fecha límite pasada. */
export function plazoAbierto(item: TimelineItem, ahora: Date): PlazoVisual | null {
  const plazo = estaCerrada(item.estado) ? null : plazoVisual(item.fecha_limite, ahora.getTime());
  return plazo?.banda === "pasado" ? null : plazo;
}

/**
 * Valor por el que se ordena una celda: el origen, por el nombre que se ve. El
 * cierre de lo que ya no admite oferta cuenta como vacío: va al final, o «lo que
 * antes cierra» empezaría por lo cerrado.
 */
function valorDeOrden(item: TimelineItem, clave: keyof TimelineItem, ahora: Date): string | number | null {
  if (clave === "fuente") return fuenteOrigen(item.fuente)?.corta ?? null;
  if (clave === "fecha_limite" && !plazoAbierto(item, ahora)) return null;
  const valor = item[clave];
  return valor ?? null;
}

/**
 * Copia ordenada de las filas. Las celdas vacías van siempre al final: con un
 * importe sin declarar arriba del todo, «de mayor a menor» empezaba por rayas.
 */
export function ordenarPublicaciones(
  items: readonly TimelineItem[],
  clave: keyof TimelineItem,
  direccion: DireccionOrden,
  ahora: Date,
): TimelineItem[] {
  const signo = direccion === "asc" ? 1 : -1;
  return [...items].sort((a, b) => {
    const izquierda = valorDeOrden(a, clave, ahora);
    const derecha = valorDeOrden(b, clave, ahora);
    if (izquierda == null && derecha == null) return 0;
    if (izquierda == null) return 1;
    if (derecha == null) return -1;
    if (typeof izquierda === "number" && typeof derecha === "number") {
      return signo * (izquierda - derecha);
    }
    return signo * String(izquierda).localeCompare(String(derecha), "es", { sensitivity: "base" });
  });
}

/** Extremos de la barra de importe, en potencias de diez: de 100 € a 10 M€. */
const LOG_MIN = 2;
const LOG_MAX = 7;

/**
 * Ancho (0–100) de la barra de importe de una fila, en escala logarítmica.
 * Lineal, un contrato de 16 M€ dejaba a los demás en un píxel: el 71 % de lo
 * que se publica no llega a 1.000 €. Con importe, al menos un trazo de 2.
 */
export function anchoImporte(importe: number | null | undefined): number {
  if (importe == null || importe <= 0) return 0;
  const proporcion = (Math.log10(importe) - LOG_MIN) / (LOG_MAX - LOG_MIN);
  return Math.min(100, Math.max(2, proporcion * 100));
}

/**
 * La fecha de la fila: «hoy 09:05» y «ayer 17:32» para lo reciente, que es lo
 * que la tabla enseña casi siempre, y la fecha a secas para lo anterior. Sin
 * hora publicada, «hoy» y nada más: leída como medianoche salía «hoy 01:00».
 * En el día y la hora de Madrid, como las demás fechas del expediente.
 */
export function fechaPublicacionCorta(fecha: string | null | undefined, ahora: Date): string {
  if (!fecha) return EMPTY;
  const conHora = tieneHora(fecha);
  const dia = conHora ? fecha : fecha.slice(0, 10);
  const dias = daysLeft(dia, ahora.getTime());
  if (dias === null) return EMPTY;
  if (dias !== 0 && dias !== -1) return formatFechaExpediente(dia);
  const cuando = dias === 0 ? "hoy" : "ayer";
  return conHora ? `${cuando} ${formatHoraMinuto(fecha, "es-ES", ZONA_ES)}` : cuando;
}
