/** Etiquetado de la ficha de un webhook: formato de plantilla y fechas. */

import { formatDateTime } from "@/lib/utils";

const EMPTY = "—";

/** Formatos de plantilla (D13). El valor válido lo decide el backend; esto es solo su nombre. */
export const FORMATO_LABEL: Record<string, string> = {
  json: "JSON (genérico)",
  slack_blocks: "Slack · Block Kit",
  teams_adaptive_card: "Teams · Adaptive Card",
};

/** Fecha de una entrega; `—` si no hay ninguna todavía o si viene ilegible. */
export function formatDate(value: string | null | undefined): string {
  if (!value) return EMPTY;
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? EMPTY : formatDateTime(date);
}
