import type { Pursuit } from "@/hooks/use-pursuits";
import type { Schemas } from "@/lib/api-types";

/** Cómo está la revisión de la entrega, en una línea. */
export function estadoDeRevision(control: Schemas["ControlOferta"]): string {
  if (control.revisar) return "Ha cambiado la oferta";
  if (control.vigente) {
    return control.historial[0]?.excepcion ? "Revisión confirmada con excepción" : "Revisión confirmada";
  }
  return control.pendiente_segunda ? "Pendiente de revisión por otra persona" : "Sin confirmar";
}

/** Los bloqueos de `services/control_oferta.py` que ya son un paso de la salida de fase. */
const BLOQUEOS_DE_UN_PASO: readonly string[] = [
  "Falta la decisión GO.",
  "Asigna un responsable de la oferta.",
  "Falta el precio de la oferta.",
];

/**
 * Los bloqueos del control de entrega que la lista de pasos no dice ya. La API
 * los manda como frase, sin código: si una cambia allí, el bloqueo sale dos
 * veces, pero no se pierde.
 */
export function bloqueosAparte(
  control: Pick<Schemas["ControlOferta"], "bloqueos" | "requisitos">,
  pursuit: Pick<Pursuit, "offer_price_eur">,
): string[] {
  const delKit = (control.requisitos ?? []).filter((item) => !item.listo).map((item) => ` · ${item.nombre}: `);
  return control.bloqueos.filter((bloqueo) => {
    if (delKit.some((documento) => bloqueo.includes(documento))) return false;
    // Un precio a cero da el paso por hecho y el control no lo acepta.
    return !BLOQUEOS_DE_UN_PASO.includes(bloqueo) || (pursuit.offer_price_eur === 0 && bloqueo.includes("precio"));
  });
}
