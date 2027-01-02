/**
 * F4.3 — lógica de los contratos ganados, fuera del componente para poder
 * probarla sin montar nada.
 */
import type { Schemas } from "@/lib/api-types";

export type ContratoCartera = Schemas["ContratoCartera"];

/**
 * Cuánto falta, en palabras. `null` en `meses_restantes` es «sin fecha de
 * fin», y se dice así: el backend no inventa un año por defecto y la pantalla
 * tampoco.
 */
export function plazoRestante(contrato: ContratoCartera): string {
  const meses = contrato.meses_restantes;
  if (meses == null) return "Sin fecha de fin";
  // No «vencido»: puede seguir en prórroga sin que se haya publicado.
  if (meses < 0) return "Ya pasó su fecha de fin";
  if (meses === 0) return "Vence este mes";
  if (meses === 1) return "Vence en 1 mes";
  return `Vence en ${meses} meses`;
}

/** Urgencia visual: las ventanas de aviso del backend son 6, 3 y 1 meses. */
export function urgenciaCartera(contrato: ContratoCartera): "vencido" | "pronto" | "normal" | "sin_fecha" {
  const meses = contrato.meses_restantes;
  if (meses == null) return "sin_fecha";
  if (meses < 0) return "vencido";
  return meses <= 6 ? "pronto" : "normal";
}

const ORIGEN_FIN: Record<string, { texto: string; explicacion: string }> = {
  publicada: { texto: "publicada", explicacion: "Fecha de fin publicada por la fuente." },
  duracion: {
    texto: "estimada",
    explicacion: "Calculada con la fecha de inicio y la duración: la fuente no publicó fecha de fin.",
  },
  prorroga: {
    texto: "con prórroga",
    explicacion: "La fecha de fin incluye las prórrogas registradas en los eventos del contrato.",
  },
  manual: { texto: "manual", explicacion: "Fecha de fin introducida por el equipo." },
};

/** De dónde sale la fecha de fin (ADR-014: una estimada no se lee como publicada). */
export function origenFin(origen: string | null | undefined) {
  return origen ? (ORIGEN_FIN[origen] ?? { texto: origen, explicacion: origen }) : null;
}
