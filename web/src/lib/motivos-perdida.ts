/**
 * F3.1 — motivos de pérdida codificados (D37).
 *
 * La lista es **cerrada** a propósito: una lista abierta no se puede agregar,
 * y el reparto «perdemos por precio en el 60 % de los casos» es justo lo que
 * esta pieza existe para poder decir. El orden y los códigos salen del
 * contrato (`PursuitUpdate.outcome_reason_code`): un código que el backend
 * retire o renombre deja de compilar aquí.
 *
 * `sin_codificar` **no** es un motivo: es la etiqueta con la que el backend
 * cuenta los cierres anteriores a F3.1. Tiene etiqueta legible porque aparece
 * en el reparto, pero no se ofrece en el selector.
 */
import type { PursuitMetrics, PursuitUpdate, Schemas } from "@/lib/api-types";

/** Cualquier código que admite el cierre: los de pérdida y los de retirada. */
export type MotivoCierre = NonNullable<PursuitUpdate["outcome_reason_code"]>;

export type MotivoPerdida = NonNullable<Schemas["PuntuacionesLote"]["motivo_sugerido"]>;

export const MOTIVOS_PERDIDA = [
  { codigo: "precio", etiqueta: "Precio", ayuda: "Otra oferta fue más barata." },
  { codigo: "tecnica", etiqueta: "Oferta técnica", ayuda: "Perdimos en los criterios de valor." },
  { codigo: "solvencia", etiqueta: "Solvencia", ayuda: "No acreditamos la solvencia exigida." },
  { codigo: "plazo", etiqueta: "Plazo", ayuda: "No llegamos a presentar a tiempo o completo." },
  {
    codigo: "desierto_o_anulado",
    etiqueta: "Desierto o anulado",
    ayuda: "El órgano no adjudicó a nadie.",
  },
  { codigo: "no_presentada", etiqueta: "No presentada", ayuda: "Decidimos no presentar al final." },
  { codigo: "otro", etiqueta: "Otro", ayuda: "Explica el motivo en la nota de cierre." },
] as const satisfies ReadonlyArray<{ codigo: MotivoPerdida; etiqueta: string; ayuda: string }>;

/**
 * Por qué no se va. Lista aparte porque la pregunta es otra: «precio» y
 * «oferta técnica» solo tienen sentido tras presentar, y a quien se retira le
 * faltaba poder decir que no encaja o que no hay equipo. Los códigos que
 * comparte con la de pérdidas llevan la misma etiqueta, salvo `no_presentada`:
 * al elegirlo se dice «Se nos pasó», y en los informes sigue como «No
 * presentada» (`etiquetaMotivo`), que vale también para los cierres antiguos.
 */
export const MOTIVOS_RETIRADA = [
  { codigo: "no_encaja", etiqueta: "No encaja", ayuda: "El objeto no es lo que hacemos." },
  { codigo: "sin_capacidad", etiqueta: "Sin capacidad", ayuda: "No hay equipo para esas fechas." },
  { codigo: "sin_rentabilidad", etiqueta: "Sin rentabilidad", ayuda: "El presupuesto no cubre el coste." },
  { codigo: "sin_socio", etiqueta: "Sin socio", ayuda: "Hacía falta un socio y no lo hay." },
  { codigo: "rival_instalado", etiqueta: "Rival instalado", ayuda: "El contrato tiene un claro favorito." },
  { codigo: "solvencia", etiqueta: "Solvencia", ayuda: "No acreditamos la solvencia exigida." },
  { codigo: "plazo", etiqueta: "Plazo", ayuda: "No da tiempo a preparar la oferta." },
  { codigo: "desierto_o_anulado", etiqueta: "Desierto o anulado", ayuda: "El órgano no adjudicó a nadie." },
  { codigo: "no_presentada", etiqueta: "Se nos pasó", ayuda: "El plazo acabó sin que nadie lo decidiera." },
  { codigo: "otro", etiqueta: "Otro", ayuda: "Ninguna de las anteriores." },
] as const satisfies ReadonlyArray<{ codigo: MotivoCierre; etiqueta: string; ayuda: string }>;

/** Etiqueta de los cierres anteriores a F3.1 en el reparto. */
const SIN_CODIFICAR = "sin_codificar";

/** Texto legible de un motivo, incluido `sin_codificar`; el código crudo si es desconocido. */
export function etiquetaMotivo(codigo: string): string {
  if (codigo === SIN_CODIFICAR) return "Sin codificar";
  return [...MOTIVOS_PERDIDA, ...MOTIVOS_RETIRADA].find((motivo) => motivo.codigo === codigo)?.etiqueta ?? codigo;
}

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

/**
 * Las pérdidas de verdad: `pursuits_lost` es el recuento de cierres con ese
 * resultado y lleva dentro las desiertas y anuladas, que no ganó nadie y que
 * la tasa de éxito y el reparto por motivo ya dejan fuera.
 */
export function perdidasAnteOtro(metrics: Pick<PursuitMetrics, "pursuits_lost" | "pursuits_desiertas">): number {
  return metrics.pursuits_lost - metrics.pursuits_desiertas;
}

export type RepartoPerdidas =
  | { estado: "publicable"; filas: NonNullable<PursuitMetrics["perdidas_por_motivo"]> }
  | { estado: "insuficiente"; perdidas: number; minimo: number };

/**
 * El reparto tal como se puede pintar. El mínimo lo aplica el backend —por
 * debajo devuelve la lista vacía—; aquí sólo se distingue «vacío porque no
 * llega» de «hay reparto», para decir cuántas faltan en vez de un hueco mudo.
 */
export function repartoPerdidas(metrics: PursuitMetrics): RepartoPerdidas {
  return reparto(metrics.perdidas_por_motivo, perdidasAnteOtro(metrics), metrics.perdidas_n_minimo);
}

/** Lo mismo para las retiradas, con el mismo mínimo. */
export function repartoRetiradas(metrics: PursuitMetrics): RepartoPerdidas {
  const retiradas = metrics.oportunidades_por_estado?.find((estado) => estado.estado === "withdrawn")?.n ?? 0;
  return reparto(metrics.retiradas_por_motivo, retiradas, metrics.perdidas_n_minimo);
}

function reparto(filas: PursuitMetrics["perdidas_por_motivo"] = [], perdidas: number, minimo: number): RepartoPerdidas {
  return filas.length > 0 ? { estado: "publicable", filas } : { estado: "insuficiente", perdidas, minimo };
}
