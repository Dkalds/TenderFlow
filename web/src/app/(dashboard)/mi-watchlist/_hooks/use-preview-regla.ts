"use client";

/**
 * F5.5 — vista previa de ruido de una regla: cuántos expedientes casan hoy y
 * cuántos casaron cada una de las últimas ocho semanas.
 *
 * Todo lo que se pinta viene de `POST /watchlist/rules/preview`: la serie, el
 * umbral y si la regla es ruidosa (`ruido_alto`). El cliente no recalcula la
 * media ni compara con el umbral: el aviso tiene que ser el mismo lo pinte
 * quien lo pinte.
 */

import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { apiMutate } from "@/lib/api-client";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import type { Schemas } from "@/lib/api-types";
import type { RuleBody, RuleFormState } from "./watchlist-rule-types";

export type PreviewRegla = Schemas["PreviewResult"];

const PREVIEW_URL = "/api/v1/watchlist/rules/preview";

export function usePreviewRegla() {
  return useMutation({
    // El fallo lo pinta en línea quien llama (alta y edición): sin esto salía
    // además el toast global, dos avisos para un fallo (D6).
    meta: META_ERROR_EN_LINEA,
    mutationFn: (body: RuleBody) => apiMutate<PreviewRegla>("POST", PREVIEW_URL, body),
  });
}

/** Los seis campos del alta rápida (`nuevaRegla` en `lib/forms/esquemas.ts`). */
export type ValoresNuevaRegla = Pick<
  RuleFormState,
  "keyword" | "tecnologia" | "cpv" | "min_importe" | "ccaa" | "frequency"
>;

/**
 * Criterios que llegan en el prefill y el alta rápida no tiene como campo: el
 * órgano, el procedimiento (código CODICE) y el plazo («en plazo» son cero días
 * de margen) que el Investigador entendió de la frase. `NuevaReglaCard` los
 * enseña («Además filtra por») y deja quitarlos: un filtro que se guarda sin
 * verse es una alerta que no avisa sin explicación.
 */
export type CriteriosDelPrefill = Pick<RuleFormState, "organo" | "procedimiento" | "plazo_min_dias">;

export const SIN_CRITERIOS_DEL_PREFILL: CriteriosDelPrefill = { organo: "", procedimiento: "", plazo_min_dias: "" };

/** Los criterios del prefill y cómo vaciarlos (al crear la regla o con «Quitar»). */
export function useCriteriosDelPrefill({ organo, procedimiento, plazo_min_dias }: CriteriosDelPrefill) {
  const [criterios, setCriterios] = useState<CriteriosDelPrefill>(() => ({ organo, procedimiento, plazo_min_dias }));
  return [criterios, () => setCriterios(SIN_CRITERIOS_DEL_PREFILL)] as const;
}

export function hayCriteriosDelPrefill({ organo, procedimiento, plazo_min_dias }: CriteriosDelPrefill): boolean {
  return Boolean(organo.trim() || procedimiento || plazo_min_dias);
}

/**
 * El alta rápida como regla entera: sus campos, lo que trajo el prefill —venía
 * en la búsqueda desde la que se pulsó «crear regla», y perderlo la haría nacer
 * más ancha de lo que se estaba mirando— y el resto de criterios sin filtrar,
 * que se afinan en el panel de edición. De aquí salen el alta, su vista previa
 * y si hay algún criterio: la previa mide la regla que se guarda.
 */
export function reglaDelAlta(valores: ValoresNuevaRegla, prefill: CriteriosDelPrefill): RuleFormState {
  return { ...valores, ...prefill, tipo_contrato: "", banda_min: "" };
}

/**
 * `ruido_avisado` de `regla_creada`: qué dijo la vista previa **de esta misma
 * regla**. Sin vista previa, o con una de otros criterios, no se sabe y no se
 * manda: contar como «no avisado» a quien no la pidió inflaría el «no».
 */
export function ruidoAvisado(
  previa: { data?: PreviewRegla; variables?: RuleBody },
  body: RuleBody,
): "si" | "no" | undefined {
  if (!previa.data || !previa.variables) return undefined;
  if (JSON.stringify(previa.variables) !== JSON.stringify(body)) return undefined;
  return previa.data.ruido_alto ? "si" : "no";
}
