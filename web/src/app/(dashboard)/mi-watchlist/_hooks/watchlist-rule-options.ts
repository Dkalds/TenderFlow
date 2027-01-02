/**
 * Catálogos de los selectores del formulario de reglas.
 *
 * Son copy y listas fijas, no dato derivado: lo que el usuario lee al elegir
 * frecuencia, banda, procedimiento o tipo de contrato. Viven aparte de
 * `use-watchlist-rules.ts` porque los consumen las piezas de `_components/`,
 * que no traducen nada del contrato y no tienen por qué importar el módulo que
 * sí lo hace.
 */

import { diaISO, foldText, formatVentana } from "@/lib/utils";
import type { Frequency, ProvinciaDeFiltro } from "./watchlist-rule-types";

export const CCAA_FALLBACK = [
  "Andalucia",
  "Aragon",
  "Asturias",
  "Baleares",
  "Canarias",
  "Cantabria",
  "Castilla y Leon",
  "Castilla-La Mancha",
  "Cataluna",
  "Ceuta",
  "Comunidad Valenciana",
  "Extremadura",
  "Galicia",
  "La Rioja",
  "Madrid",
  "Melilla",
  "Murcia",
  "Navarra",
  "Pais Vasco",
];

/**
 * Valor del filtro → etiqueta con ortografía. Los valores de `CCAA_FALLBACK`
 * son los del filtro (viajan tal cual a la API, sin tilde), así que el texto
 * que lee el usuario sale de aquí y no se reescribe el valor. Los valores que
 * llegan de `meta/filters` y no están en el mapa se enseñan como vienen.
 */
const CCAA_ETIQUETA: Record<string, string> = {
  Andalucia: "Andalucía",
  Aragon: "Aragón",
  "Castilla y Leon": "Castilla y León",
  Cataluna: "Cataluña",
  "Pais Vasco": "País Vasco",
};

export function ccaaLabel(valor: string): string {
  return CCAA_ETIQUETA[valor] ?? valor;
}

/** ¿La provincia puede ir con esa comunidad? Sin una de las dos, o si el catálogo no la trae, sí. */
export function esDeLaComunidad(provincia: string, ccaa: string, catalogo: ProvinciaDeFiltro[]): boolean {
  const suya = catalogo.find((p) => p.nombre === provincia)?.ccaa;
  return !ccaa || !suya || foldText(suya) === foldText(ccaa);
}

/** La ventana de cierre en palabras; si ya pasó lo dice, porque esa regla no volverá a avisar. */
export function textoCierre(desde: string | null | undefined, hasta: string | null | undefined): string | null {
  const ventana = formatVentana(desde, hasta);
  return ventana && hasta && hasta < diaISO() ? `${ventana} (ya pasó)` : ventana;
}

/** El criterio de poca competencia: «Hasta 2 ofertas esperadas». */
export const textoOfertas = (maximo: number | string): string =>
  `Hasta ${maximo} ${Number(maximo) === 1 ? "oferta esperada" : "ofertas esperadas"}`;

/**
 * Etiquetas del selector de frecuencia.
 *
 * `immediate` NO es inmediata y llamarla así prometía una actualidad que la
 * ingesta no da: el job de alertas entrega en el siguiente run de digests y ese
 * cron corre cada 4 horas (`scheduler/watchlist_rules_alerts.py`), así que el
 * peor caso son ~4 h. El proyecto ya retiró «tiempo real» del login por esta
 * misma razón; el valor del contrato se queda como está y solo cambia lo que
 * lee el usuario.
 */
export const FREQ_LABEL: Record<Frequency, string> = {
  immediate: "En cuanto se detecte (hasta ~4 h)",
  daily: "Diaria",
  weekly: "Semanal",
};

/** Las mismas, en el conmutador y en la placa de la regla: caben en una palabra o tres. */
export const FREQ_CORTA: { value: Frequency; label: string }[] = [
  { value: "immediate", label: "Cada 4 horas" },
  { value: "daily", label: "Diaria" },
  { value: "weekly", label: "Semanal" },
];

/**
 * Bandas del Radar como umbral mínimo. El texto explica lo que el nombre de la
 * banda no dice: elegir una acota además al universo puntuable —abiertas y en
 * plazo—, que es el conjunto sobre el que el Radar calcula esa banda.
 */
export const BANDA_OPTIONS: { value: string; label: string }[] = [
  { value: "Tibia", label: "Tibia o mejor" },
  { value: "Atractiva", label: "Atractiva o mejor" },
  { value: "Caliente", label: "Solo Caliente" },
];

/**
 * Nota bajo el selector: la latencia es de la ingesta, no de la frecuencia
 * elegida, y para un plazo que vence hoy ninguna frecuencia es suficiente.
 */
export const FREQ_NOTE =
  "Outvey revisa las fuentes cada 4 horas: ninguna frecuencia entrega antes. Para un plazo que vence hoy, la fuente oficial sigue siendo el perfil del contratante.";

/** Lista de CCAA del selector: las de `meta/filters` si llegaron, y si no el fallback local. */
export function ccaaOptions(metaCcaas: string[] | undefined): string[] {
  return metaCcaas?.length ? metaCcaas : CCAA_FALLBACK;
}
