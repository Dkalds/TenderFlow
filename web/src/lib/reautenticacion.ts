/**
 * El 403 de «vuelve a entrar» (`require_recent_session` en la API).
 *
 * Las acciones sensibles —activar o quitar el segundo factor, acuñar, rotar o
 * revocar claves, borrar una organización— solo se aceptan poco después de
 * iniciar sesión. Pasado ese margen la API responde 403 con un `type` propio
 * (`TIPO_REAUTENTICACION` en `api/errors.py`), y ese 403 tiene arreglo: cerrar
 * sesión y volver a entrar. Decir «no tienes permiso» sería falso, y el texto
 * en inglés del `detail` no es contrato de nada.
 */
import { apiMutate, ApiError } from "@/lib/api-client";
import type { QueryFeedbackMeta } from "@/lib/query-feedback";
import { reportError } from "@/lib/report-error";

/** Identificador del contrato de errores, no una URL que se pida. */
export const TIPO_REAUTENTICACION = "https://licitaciones-sap/errors/reauthentication-required";

/** ¿El fallo se arregla volviendo a entrar? */
export function pideReautenticacion(error: unknown): boolean {
  return error instanceof ApiError && error.status === 403 && error.tipo === TIPO_REAUTENTICACION;
}

/** El login, con la vuelta a esta misma pantalla y vista (`?redirect=`). */
export function destinoTrasVolver(ruta: string, consulta: string): string {
  return `/login?redirect=${encodeURIComponent(ruta + consulta)}`;
}

/**
 * `POST /auth/logout`. Un fallo se reporta con la etiqueta de quien cierra y
 * no se propaga: quien llama navega al login igualmente, y allí la sesión se
 * comprueba de nuevo. Función y no `useMutation`: tras ella la página se
 * recarga entera y no queda caché que invalidar.
 */
export async function cerrarSesion(contexto: string): Promise<void> {
  try {
    await apiMutate("POST", "/api/v1/auth/logout");
  } catch (error) {
    reportError(contexto, error);
  }
}

/**
 * Cierra la sesión y lleva al login con la vuelta preparada.
 *
 * Cerrarla primero no es un detalle: con la cookie viva el login ofrece
 * «Continuar» con la misma sesión antigua (`sesion-abierta.tsx`), y el 403
 * volvería a salir. `irA` existe para los tests; por defecto es una navegación
 * completa, que además vacía la caché de la sesión anterior.
 */
export async function volverAEntrar(
  irA: (destino: string) => void = (destino) => {
    window.location.href = destino;
  },
): Promise<void> {
  await cerrarSesion("volverAEntrar.logout");
  irA(destinoTrasVolver(window.location.pathname, window.location.search));
}

/**
 * `meta` de una mutación sensible que avisa con toast: si la sesión es antigua,
 * el aviso ofrece volver a entrar en vez del `detail` de la API, técnico y en
 * inglés. Aquí y no en el aviso global, que lo cargan todas las pantallas.
 */
export const META_SESION_RECIENTE = {
  errorDescription: (error) =>
    pideReautenticacion(error)
      ? "Por seguridad, solo se acepta poco después de iniciar sesión. Vuelve a entrar y repítelo."
      : undefined,
  accion: (error) =>
    pideReautenticacion(error) ? { label: "Volver a entrar", onClick: () => void volverAEntrar() } : undefined,
} satisfies QueryFeedbackMeta;
