/**
 * Cómo se lee en el historial un cambio en las obligaciones de un contrato.
 *
 * Los escribe `db/repositories/pursuits.py::OBLIGACION_EVENT_TYPE`. El nombre
 * solo viaja al aceptarla o añadirla; en el resto basta con qué se hizo, y el
 * detalle está en la cartera. Corregir una revisión es otro evento y se cuenta
 * como tal.
 */
import type { PursuitDetail } from "@/lib/api-types";

type PursuitEvent = NonNullable<PursuitDetail["events"]>[number];

const TITULO: Record<string, string> = {
  vigente: "Obligación del contrato en seguimiento",
  descartada: "Obligación del contrato descartada",
  tarea: "Fecha puesta a la próxima revisión de una obligación",
};

export function obligacionDe(
  evento: PursuitEvent,
): { titulo: string; documento: string | null } | null {
  if (evento.event_type !== "obligacion_contrato") return null;
  const payload = evento.payload as Record<string, unknown> | undefined;
  const contenido = payload?.contenido as Record<string, unknown> | null | undefined;
  const documento = typeof contenido?.titulo === "string" ? contenido.titulo : null;
  if (payload?.accion === "revision") {
    const que = payload.corrige != null ? "Revisión corregida" : "Obligación revisada";
    return { titulo: `${que}: ${payload.cumple === true ? "cumple" : "no cumple"}`, documento };
  }
  const titulo = TITULO[String(payload?.accion)] ?? "Obligación del contrato actualizada";
  return { titulo, documento };
}
