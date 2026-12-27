/** Qué le pasó a una pregunta al órgano, según el estado que trae el evento. */
const PREGUNTA_LEGIBLE: Record<string, string> = {
  borrador: "Pregunta al órgano en borrador",
  enviada: "Pregunta al órgano marcada como enviada",
  respondida: "Respuesta del órgano registrada",
  descartada: "Pregunta al órgano descartada",
};

/**
 * Un evento `pregunta_organo` del historial de la oportunidad, en palabras. Lo
 * escribe `db/repositories/pursuits.py::PREGUNTA_EVENT_TYPE`. El payload lleva
 * solo lo que cambió: sin `estado` es una corrección, y el texto viaja cuando
 * nace la pregunta o se reescribe.
 */
export function preguntaDeEvento(evento: {
  event_type: string;
  payload?: Record<string, unknown>;
}): { titulo: string; texto: string | null } | null {
  if (evento.event_type !== "pregunta_organo") return null;
  const { estado, texto } = evento.payload ?? {};
  return {
    titulo: (typeof estado === "string" && PREGUNTA_LEGIBLE[estado]) || "Pregunta al órgano corregida",
    texto: typeof texto === "string" ? texto : null,
  };
}
