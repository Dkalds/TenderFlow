/**
 * Persistencia local de la consola del Investigador: ajustes e historial.
 *
 * El historial es solo la caché de `/api/v1/me/consultas-recientes`
 * (`_hooks/use-ajustes.ts`); los ajustes sí viven aquí.
 *
 * Solo `localStorage` (vía `@/lib/storage`, que tolera su ausencia). Se lee
 * después del montaje, nunca durante el render del servidor: leerlo antes
 * rompía la hidratación.
 */

import { getJSON, setJSON } from "@/lib/storage";
import type { InvestigadorConfig } from "./types";

const CONFIG_KEY = "investigador_config";
const HISTORY_KEY = "search_history";
/** El historial de este navegador ya se subió a la cuenta (o la cuenta ya tenía uno). */
const HISTORY_SUBIDO_KEY = "search_history_subido";

/** Identidad del usuario activo para aislar su caché en un navegador compartido. */
export type IdentidadUsuario = string | number | null | undefined;

function alcanceDe(identidad: IdentidadUsuario): string | null {
  if (typeof identidad === "number" && Number.isFinite(identidad)) return String(identidad);
  if (typeof identidad === "string") {
    const limpia = identidad.trim().toLowerCase();
    return limpia.length > 0 ? limpia : null;
  }
  return null;
}

/** Clave de `localStorage` del historial personal acotada a `identidad`, o `null` si aún no se conoce. */
export function historyKey(identidad: IdentidadUsuario): string | null {
  const alcance = alcanceDe(identidad);
  return alcance ? `${HISTORY_KEY}:${alcance}` : null;
}

/** Clave de `localStorage` de la marca de migración acotada a `identidad`, o `null` si aún no se conoce. */
export function historySubidoKey(identidad: IdentidadUsuario): string | null {
  const alcance = alcanceDe(identidad);
  return alcance ? `${HISTORY_SUBIDO_KEY}:${alcance}` : null;
}

/** Tamaño máximo del historial de consultas que se recuerda. */
export const MAX_HISTORY = 10;

export const DEFAULT_CONFIG: InvestigadorConfig = {
  topK: 10,
  model: "",
  alpha: 0.7,
  aplicarAmbito: true,
};

/**
 * Consultas de ejemplo. Cada una enseña una cosa que la caja entiende: un
 * filtro escrito en la frase, un importe, una búsqueda dentro de los pliegos,
 * el orden por fecha y una pregunta al asistente. Las anteriores prometían lo
 * que la búsqueda no hacía: tres de las cinco no devolvían ni un resultado.
 */
export const EJEMPLOS = [
  "mantenimiento SAP abiertas en Andalucía",
  "licencias de más de 500.000 € desde 2026",
  "baja temeraria",
  "últimas licitaciones de S/4HANA",
  "¿Qué es un PCAP y qué contiene?",
];

/** Con las preguntas encendidas: contratos, un ranking, una cifra y lo que vence. */
export const EJEMPLOS_PREGUNTA = [
  "licitaciones de SAP en defensa con una baja superior al 20 %",
  "contratos de Oracle que vencen en los próximos seis meses",
  "quién gana más contratos de ciberseguridad en sanidad",
  "cuánto se ha licitado de SAP en 2025 y en 2026",
  "licitaciones con una tarifa de más de 60 €/hora",
];

/** Lo que admite el deslizador «Resultados»: la primera tanda de una búsqueda. */
export const MIN_TOP_K = 1;
export const MAX_TOP_K = 50;

function enRango(valor: unknown, minimo: number, maximo: number, defecto: number): number {
  return typeof valor === "number" && Number.isFinite(valor) ? Math.min(maximo, Math.max(minimo, valor)) : defecto;
}

/**
 * Los ajustes guardados, con cada campo validado. `localStorage` lo escribe
 * cualquiera —otra versión de la consola, una extensión, la mano de quien
 * depura— y un `topK` de 500 guardado era un 422 en cada búsqueda, para
 * siempre, sin forma de arreglarlo desde la pantalla.
 */
export function loadConfig(): InvestigadorConfig {
  const raw = getJSON<Partial<Record<keyof InvestigadorConfig, unknown>>>(CONFIG_KEY, {});
  return {
    topK: Math.round(enRango(raw.topK, MIN_TOP_K, MAX_TOP_K, DEFAULT_CONFIG.topK)),
    alpha: enRango(raw.alpha, 0, 1, DEFAULT_CONFIG.alpha),
    model: typeof raw.model === "string" ? raw.model : DEFAULT_CONFIG.model,
    aplicarAmbito: typeof raw.aplicarAmbito === "boolean" ? raw.aplicarAmbito : DEFAULT_CONFIG.aplicarAmbito,
  };
}

export function saveConfig(cfg: InvestigadorConfig) {
  setJSON(CONFIG_KEY, cfg);
}

export function loadHistory(identidad?: IdentidadUsuario): string[] {
  const clave = historyKey(identidad);
  if (!clave) return [];
  const raw = getJSON<unknown>(clave, []);
  return Array.isArray(raw) ? raw.filter((h): h is string => typeof h === "string").slice(0, MAX_HISTORY) : [];
}

export function saveHistory(h: string[], identidad?: IdentidadUsuario) {
  const clave = historyKey(identidad);
  if (!clave) return;
  setJSON(clave, h);
}

export function historialSubido(identidad?: IdentidadUsuario): boolean {
  const clave = historySubidoKey(identidad);
  if (!clave) return false;
  return getJSON<unknown>(clave, false) === true;
}

export function marcarHistorialSubido(identidad?: IdentidadUsuario) {
  const clave = historySubidoKey(identidad);
  if (!clave) return;
  setJSON(clave, true);
}
