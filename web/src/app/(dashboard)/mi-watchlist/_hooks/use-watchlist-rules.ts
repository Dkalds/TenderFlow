/**
 * Traducción entre el formulario de la pantalla y el contrato de la API de
 * reglas, fuera del árbol de render.
 *
 * `mi-watchlist/page.tsx` pasaba de las 950 líneas. Lo que de verdad puede
 * romperse sin que la UI se queje no es el marcado: es que el formulario mande
 * `""` donde el contrato pide `null`. Eso vive aquí.
 *
 * El módulo se quedó otra vez sobre el techo de 300 líneas al añadir S4.4 sus
 * seis criterios, así que lo que no era traducción se ha ido a su propio
 * fichero: las formas a `watchlist-rule-types.ts`, los catálogos de los
 * selectores a `watchlist-rule-options.ts`, el deduplicado y el conteo de
 * coincidencias a `watchlist-matches.ts`. (La migración one-shot del
 * `localStorage` legacy se retiró el 2026-09-28, tres meses después de pasar
 * las reglas a servidor.)
 */
"use client";

import { importeDeUrl } from "@/lib/filter-params";
import { importeDeTexto, textoDeImporte } from "@/lib/forms/valores";
import { nombreTecnologia } from "@/lib/tecnologias";
import { ccaaLabel, textoOfertas } from "./watchlist-rule-options";
import type { ApiRule, RuleBody, RuleCriteriosS4, RuleFormState } from "./watchlist-rule-types";

export function ruleToFormState(rule: ApiRule): RuleFormState {
  return {
    keyword: rule.keyword ?? "",
    cpv: rule.cpv ?? "",
    min_importe: textoDeImporte(rule.min_importe),
    ccaa: rule.ccaa ?? "",
    frequency: rule.frequency,
    tecnologia: rule.tecnologia ?? "",
    organo: rule.organo ?? "",
    procedimiento: rule.procedimiento ?? "",
    tipo_contrato: rule.tipo_contrato ?? "",
    banda_min: rule.banda_min ?? "",
    plazo_min_dias: rule.plazo_min_dias != null ? String(rule.plazo_min_dias) : "",
    max_importe: textoDeImporte(rule.max_importe),
    provincia: rule.provincia ?? "",
    cierre_desde: rule.cierre_desde ?? "",
    cierre_hasta: rule.cierre_hasta ?? "",
    max_ofertas_esperadas: rule.max_ofertas_esperadas != null ? String(rule.max_ofertas_esperadas) : "",
    solo_relanzadas: rule.solo_relanzadas ?? false,
  };
}

/**
 * ¿La regla filtra algo? Antes bastaba con exigir palabra clave, porque era el
 * único criterio de texto. Con los de S4.4 una regla legítima puede no tener
 * ninguna («todo lo de este órgano», «todo lo Caliente en Madrid»), así que la
 * condición pasa a ser «al menos un criterio»: guardar una regla vacía
 * notificaría el mercado entero.
 */
export function tieneCriterio(form: RuleFormState): boolean {
  return Boolean(
    form.keyword.trim() ||
    form.cpv.trim() ||
    form.min_importe.trim() ||
    form.ccaa ||
    form.tecnologia ||
    form.organo.trim() ||
    form.procedimiento ||
    form.tipo_contrato ||
    form.banda_min ||
    form.plazo_min_dias.trim() ||
    form.max_importe.trim() ||
    form.provincia ||
    form.cierre_desde ||
    form.cierre_hasta ||
    form.max_ofertas_esperadas.trim() ||
    form.solo_relanzadas,
  );
}

/**
 * Cómo se llama una regla: su nombre o, si no tiene, su primer criterio con
 * texto. Las reglas guardadas antes de 2026-12 llevan de nombre el código de la
 * tecnología («CLOUD_INFRA»), y las que nacen del ámbito de la organización,
 * «Alerta por defecto · SAP»: no dicen nada que no diga el criterio.
 */
export function nombreDeRegla(
  regla: Partial<
    Pick<
      ApiRule,
      | "nombre"
      | "keyword"
      | "organo"
      | "tecnologia"
      | "cpv"
      | "provincia"
      | "ccaa"
      | "max_ofertas_esperadas"
      | "solo_relanzadas"
    >
  >,
): string | null {
  return (
    (regla.nombre !== regla.tecnologia && !regla.nombre?.startsWith("Alerta por defecto") && regla.nombre) ||
    regla.keyword ||
    regla.organo ||
    nombreTecnologia(regla.tecnologia) ||
    (regla.cpv ? `CPV ${regla.cpv}` : null) ||
    regla.provincia ||
    (regla.ccaa ? ccaaLabel(regla.ccaa) : null) ||
    (regla.max_ofertas_esperadas != null ? textoOfertas(regla.max_ofertas_esperadas) : null) ||
    (regla.solo_relanzadas ? "Parece que vuelven a salir" : null)
  );
}

/** Entero del formulario, o `null` si está vacío o no es un número usable. */
function enteroONulo(value: string): number | null {
  const parsed = Number.parseInt(value, 10);
  return Number.isFinite(parsed) && parsed >= 0 ? parsed : null;
}

/** Los criterios del panel de edición tal y como los espera el contrato. */
function criteriosDeFormulario(form: RuleFormState): RuleCriteriosS4 {
  return {
    tecnologia: form.tecnologia || null,
    organo: form.organo.trim() || null,
    procedimiento: form.procedimiento || null,
    tipo_contrato: form.tipo_contrato || null,
    banda_min: form.banda_min || null,
    plazo_min_dias: enteroONulo(form.plazo_min_dias),
    max_importe: importeDeTexto(form.max_importe),
    provincia: form.provincia || null,
    cierre_desde: form.cierre_desde || null,
    cierre_hasta: form.cierre_hasta || null,
    max_ofertas_esperadas: enteroONulo(form.max_ofertas_esperadas),
    solo_relanzadas: form.solo_relanzadas,
  };
}

/**
 * Cuerpo de la petición desde el formulario.
 *
 * Los campos vacíos viajan como `null`, no como `""`: el backend filtra por
 * «campo presente», y un string vacío es un criterio que no casa con nada.
 */
export function formStateToBody(form: RuleFormState, active: boolean): RuleBody {
  return {
    // Es lo que se lee en la tarjeta y en el correo: la tecnología, por su
    // nombre y no por su código.
    nombre: nombreDeRegla({
      keyword: form.keyword.trim(),
      organo: form.organo.trim(),
      tecnologia: form.tecnologia,
      cpv: form.cpv.trim(),
      provincia: form.provincia,
      ccaa: form.ccaa,
      max_ofertas_esperadas: enteroONulo(form.max_ofertas_esperadas),
      solo_relanzadas: form.solo_relanzadas,
    }),
    keyword: form.keyword.trim() || null,
    cpv: form.cpv.trim() || null,
    // Mismo lector que el esquema: si aceptó «1500,5», aquí no puede salir 1500.
    min_importe: importeDeTexto(form.min_importe),
    ccaa: form.ccaa || null,
    frequency: form.frequency,
    active,
    ...criteriosDeFormulario(form),
  };
}

/** Cuerpo completo de una regla existente, con parches opcionales encima. */
export function ruleToBody(rule: ApiRule, overrides: Partial<RuleBody> = {}): RuleBody {
  return {
    nombre: rule.nombre ?? null,
    keyword: rule.keyword ?? null,
    cpv: rule.cpv ?? null,
    min_importe: rule.min_importe ?? null,
    ccaa: rule.ccaa ?? null,
    frequency: rule.frequency ?? "daily",
    active: rule.active ?? true,
    // Todos los criterios viajan en CADA cuerpo: un PUT que los omitiera los
    // borraría, y el sitio donde eso pasa es el switch de activar/pausar, que
    // manda la regla entera con un `active` distinto.
    tecnologia: rule.tecnologia ?? null,
    organo: rule.organo ?? null,
    procedimiento: rule.procedimiento ?? null,
    tipo_contrato: rule.tipo_contrato ?? null,
    banda_min: rule.banda_min ?? null,
    plazo_min_dias: rule.plazo_min_dias ?? null,
    max_importe: rule.max_importe ?? null,
    provincia: rule.provincia ?? null,
    cierre_desde: rule.cierre_desde ?? null,
    cierre_hasta: rule.cierre_hasta ?? null,
    max_ofertas_esperadas: rule.max_ofertas_esperadas ?? null,
    solo_relanzadas: rule.solo_relanzadas ?? false,
    ...(rule.ccaas?.length ? { ccaas: rule.ccaas } : {}),
    ...(rule.provincias?.length ? { provincias: rule.provincias } : {}),
    ...(rule.cpvs?.length ? { cpvs: rule.cpvs } : {}),
    ...(rule.tecnologias?.length ? { tecnologias: rule.tecnologias } : {}),
    ...(rule.excluir_organos?.length ? { excluir_organos: rule.excluir_organos } : {}),
    ...(rule.excluir_cpvs?.length ? { excluir_cpvs: rule.excluir_cpvs } : {}),
    ...(rule.webhook_id != null ? { webhook_id: rule.webhook_id } : {}),
    ...overrides,
  };
}

/**
 * Prefill desde la command palette: «Crear regla con estos filtros» navega con
 * `?prefill=<JSON>`. Un JSON roto no puede tumbar la pantalla, así que se
 * ignora en silencio.
 */
export function parsePrefill(raw: string | null): Record<string, string> | null {
  if (!raw) return null;
  try {
    return JSON.parse(raw) as Record<string, string>;
  } catch {
    return null;
  }
}

/** Estado inicial del formulario «Nueva regla» a partir del prefill. */
export function prefillToFormState(prefill: Record<string, string> | null): RuleFormState {
  return {
    keyword: prefill?.q ?? "",
    // De Renovaciones, que filtra por los criterios de una regla.
    cpv: prefill?.cpv ?? "",
    // Los importes vienen de la URL, donde el punto sí es decimal.
    min_importe: textoDeImporte(importeDeUrl(prefill?.importe_min)),
    // El ámbito global admite varias CCAA; el formulario solo una.
    ccaa: prefill?.ccaa?.split(",")[0] ?? "",
    frequency: "daily",
    // El ámbito global también trae tecnología: llega con el mismo nombre que
    // usa el resto de la consola, así que se prefija igual que la CCAA.
    tecnologia: prefill?.tecnologia?.split(",")[0] ?? "",
    // Del Investigador: el órgano y el procedimiento entendidos en la frase.
    // Llegan ya de uno en uno (`alertaDeBusqueda`): un nombre de órgano puede
    // llevar comas, así que aquí no se trocea.
    organo: prefill?.organo ?? "",
    procedimiento: prefill?.procedimiento ?? "",
    tipo_contrato: prefill?.tipo_contrato ?? "",
    banda_min: "",
    // Del Investigador, «en plazo»: cero días de margen.
    plazo_min_dias: prefill?.plazo_min_dias ?? "",
    // El importe máximo y la provincia los trae también el ámbito del listado.
    max_importe: textoDeImporte(importeDeUrl(prefill?.importe_max)),
    provincia: prefill?.provincia ?? "",
    cierre_desde: prefill?.cierre_desde ?? "",
    cierre_hasta: prefill?.cierre_hasta ?? "",
    max_ofertas_esperadas: prefill?.ofertas_max ?? "",
    solo_relanzadas: false,
  };
}
