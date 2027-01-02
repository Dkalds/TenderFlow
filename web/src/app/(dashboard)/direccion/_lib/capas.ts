/**
 * Las seis preguntas de Dirección › Detalle, de arriba abajo. La abierta va en
 * `?capa=`: así cada cifra de Resultado enlaza a la suya.
 */
import type { PeriodoClave } from "@/lib/periodo";

/** Con el que entra Dirección; no se escribe en la URL. */
export const PERIODO_DIRECCION: PeriodoClave = "12m";

export const CAPAS = [
  { clave: "previsto", pregunta: "¿Te fías del previsto?" },
  { clave: "donde", pregunta: "¿Dónde ganas?" },
  { clave: "perdidas", pregunta: "¿Por qué no salen?" },
  { clave: "radar", pregunta: "¿Acierta el Radar?" },
  { clave: "coste", pregunta: "¿Cuánto cuesta ofertar?" },
  { clave: "cierres", pregunta: "¿Qué pasó con cada una?" },
] as const;

export type Capa = (typeof CAPAS)[number]["clave"];

export function enlaceDetalle(capa: Capa, periodo: PeriodoClave): string {
  const query = new URLSearchParams({ vista: "detalle", capa });
  if (periodo !== PERIODO_DIRECCION) query.set("periodo", periodo);
  return `/direccion?${query}`;
}

/** El periodo elegido dentro de una frase: «12 de 29 cerradas en los últimos 12 meses». */
export function enElPeriodo(periodo: PeriodoClave): string {
  return {
    "12m": "en los últimos 12 meses",
    anio: "este año",
    anio_pasado: "el año pasado",
    historico: "en todo el histórico",
  }[periodo];
}
