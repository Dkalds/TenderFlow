/**
 * Configuración que viene del entorno, nunca escrita a mano (ADR-014).
 */

/**
 * Origen de la API para llamadas desde el servidor.
 *
 * `next.config.ts` reescribe `/api/*` hacia el backend, pero esos rewrites los
 * aplica el proxy a las peticiones que **entran** desde el navegador: un
 * `fetch` que hace el propio servidor de Next no pasa por ahí. Hay que apuntar
 * al backend directamente.
 */
export function origenApi(): string {
  // fdi-allow:localhost-url — fallback de desarrollo para fetch SSR; no es dato renderizado.
  return process.env.API_BASE_URL ?? "http://localhost:8080";
}
