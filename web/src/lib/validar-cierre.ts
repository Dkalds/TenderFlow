/** Lo que el editor comprueba al cerrar. Aparte de `motivos-perdida`, que va en la carga inicial del tablero. */
import { MOTIVOS_PERDIDA, type MotivoPerdida } from "@/lib/motivos-perdida";

export function esMotivoPerdida(valor: string): valor is MotivoPerdida {
  return MOTIVOS_PERDIDA.some((motivo) => motivo.codigo === valor);
}

/**
 * Error de validación del cierre, o `null` si se puede guardar.
 *
 * Replica en cliente la regla del backend (`lost` sin código → 422) para que
 * el aviso llegue antes de pulsar Guardar, y añade la de D37 que el backend no
 * comprueba: «otro» va **con texto**, porque un «otro» sin explicación es un
 * cierre sin motivo con otra etiqueta.
 */
export function errorDeCierre(outcome: string, codigo: string | null | undefined, nota: string): string | null {
  if (outcome !== "lost") return null;
  if (!codigo) return "Elige el motivo de la pérdida: es obligatorio al cerrar como perdida.";
  if (codigo === "otro" && !nota.trim()) {
    return "Con «Otro», explica el motivo en la nota de cierre.";
  }
  return null;
}

/**
 * Cierre anterior a F3.1 que se puede completar: perdida y sin código. La UI
 * lo ofrece en vez de dejarlo contado para siempre como `sin_codificar`.
 */
export function pideCodificar(pursuit: { outcome: string; outcome_reason_code?: string | null }): boolean {
  return pursuit.outcome === "lost" && !pursuit.outcome_reason_code;
}
