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
import { foldText } from "@/lib/utils";
import { esDeLaComunidad } from "./watchlist-rule-options";
import type { ApiRule, ProvinciaDeFiltro, RuleBody, RuleFormState } from "./watchlist-rule-types";

export type PreviewRegla = Schemas["PreviewResult"];

export const PREVIEW_URL = "/api/v1/watchlist/rules/preview";

export function usePreviewRegla(organizationId?: number | null, rule?: ApiRule) {
  const url = rule ? `${PREVIEW_URL}?comparar_regla_id=${rule.id}` : PREVIEW_URL;
  return useMutation({
    // El fallo lo pinta en línea quien llama (alta y edición): sin esto salía
    // además el toast global, dos avisos para un fallo (D6).
    meta: META_ERROR_EN_LINEA,
    mutationFn: (body: RuleBody) =>
      apiMutate<PreviewRegla>("POST", url, {
        ...body,
        organization_id: organizationId ?? undefined,
        visibility: rule?.visibility,
      }),
  });
}

/** Los seis campos del alta rápida (`nuevaRegla` en `lib/forms/esquemas.ts`). */
export type ValoresNuevaRegla = Pick<
  RuleFormState,
  "keyword" | "tecnologia" | "cpv" | "min_importe" | "ccaa" | "frequency"
>;

export const SIN_CRITERIOS_DEL_PREFILL = {
  organo: "",
  procedimiento: "",
  tipo_contrato: "",
  plazo_min_dias: "",
  max_importe: "",
  provincia: "",
  cierre_desde: "",
  cierre_hasta: "",
  max_ofertas_esperadas: "",
};

/**
 * Criterios que llegan en el prefill y el alta rápida no tiene como campo: lo
 * que el Investigador entendió de la frase —el órgano, el procedimiento (código
 * CODICE), el plazo («en plazo» son cero días de margen), el importe máximo, la
 * provincia y la ventana de cierre—, y el tipo de contrato que trae Renovaciones.
 * `NuevaReglaCard` los enseña («Además filtra
 * por») y deja quitarlos: un filtro que se guarda sin verse es una alerta que
 * no avisa sin explicación.
 */
export type CriteriosDelPrefill = typeof SIN_CRITERIOS_DEL_PREFILL;

const CLAVES_DEL_PREFILL = Object.keys(SIN_CRITERIOS_DEL_PREFILL) as (keyof CriteriosDelPrefill)[];

/**
 * Los criterios del prefill, cómo vaciarlos (al crear la regla o con «Quitar») y
 * la provincia que no se puede guardar, si la hay.
 *
 * El Investigador manda la provincia con el nombre del catálogo. El ámbito del
 * listado trae lo que se escribió a mano («sevilla»), varias juntas o una que el
 * catálogo no tiene (Madrid: su comunidad ya es ella), y la API rechaza lo que
 * no conoce. Sin catálogo (aún cargando, o sin red) va tal cual. Con otra
 * comunidad en el formulario se quita, igual que en el panel de edición: las dos
 * juntas no casarían con nada.
 */
export function useCriteriosDelPrefill(prefill: CriteriosDelPrefill, catalogo: ProvinciaDeFiltro[], ccaa: string) {
  const [criterios, setCriterios] = useState<CriteriosDelPrefill>(
    () => Object.fromEntries(CLAVES_DEL_PREFILL.map((clave) => [clave, prefill[clave]])) as CriteriosDelPrefill,
  );
  const escrita = criterios.provincia.trim();
  const conocida =
    catalogo.length === 0 ? escrita : catalogo.find((p) => foldText(p.nombre) === foldText(escrita))?.nombre;
  const provincia = conocida && esDeLaComunidad(conocida, ccaa, catalogo) ? conocida : "";
  return {
    criterios: { ...criterios, provincia },
    vaciar: () => setCriterios(SIN_CRITERIOS_DEL_PREFILL),
    provinciaSinGuardar: conocida == null ? escrita : "",
  };
}

export function hayCriteriosDelPrefill(criterios: CriteriosDelPrefill): boolean {
  return CLAVES_DEL_PREFILL.some((clave) => criterios[clave].trim());
}

/**
 * El alta rápida como regla entera: sus campos, lo que trajo el prefill —venía
 * en la búsqueda desde la que se pulsó «crear regla», y perderlo la haría nacer
 * más ancha de lo que se estaba mirando— y el resto de criterios sin filtrar,
 * que se afinan en el panel de edición. De aquí salen el alta, su vista previa
 * y si hay algún criterio: la previa mide la regla que se guarda.
 */
export function reglaDelAlta(valores: ValoresNuevaRegla, prefill: CriteriosDelPrefill): RuleFormState {
  return { ...valores, ...prefill, banda_min: "", solo_relanzadas: false };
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
