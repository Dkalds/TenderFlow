/**
 * Centralized toast feedback for React Query.
 *
 * Wired once in `providers.tsx` via QueryCache/MutationCache so every query and
 * mutation in the app surfaces failures (and mutation successes) consistently,
 * without each call site repeating toast logic.
 *
 * Opt out or customize per query/mutation through `meta` (see QueryFeedbackMeta).
 *
 * Aquí vive también la política de reintentos (`debeReintentar` /
 * `retrasoDeReintento`), porque decidir *si un error merece otro intento* y
 * decidir *qué se le cuenta al usuario* son la misma clasificación: "el
 * servidor no respondió" frente a "el servidor respondió que no".
 */
import { MutationCache } from "@tanstack/react-query";
import { toast } from "@/lib/toast";
import { ApiError, esAborto, MENSAJE_SIN_CONEXION, mensajePorEstado } from "@/lib/api-client";

interface AccionDeAviso {
  label: string;
  onClick: () => void;
}

/** Meta flags recognized by the global query/mutation feedback handlers. */
export interface QueryFeedbackMeta extends Record<string, unknown> {
  /**
   * No lanzar el toast de error. **Obligatorio en toda consulta cuyo error se
   * pinta en línea** (`PanelError`): un fallo es un solo aviso, y si el panel
   * ya lo dice, el toast lo repite. Usa `META_ERROR_EN_LINEA`.
   */
  silent?: boolean;
  /**
   * Título del toast de error (p. ej. «No se pudo guardar el filtro»). En una
   * mutación es **la** forma de personalizar su aviso (D6, 2026-10-25): el
   * global de `MutationCache` es el único que avisa, y la mutación no añade su
   * propio `toast.error` en `onError` ni en el `catch` de quien la llama, o el
   * mismo fallo sale dos veces.
   */
  errorTitle?: string;
  /**
   * Descripción propia para ciertos errores de una mutación (un 404 o un 409
   * que en esa acción significan algo concreto). Si devuelve `undefined`, se
   * usa la de siempre: el `detail` de la API en castellano.
   */
  errorDescription?: (error: unknown) => string | undefined;
  /** La acción también se pide en bloque: si fallan varias, el aviso se actualiza en su sitio en vez de apilarse. */
  enBloque?: boolean;
  /**
   * Qué se puede hacer desde el aviso de error de una mutación. Con ella, el aviso dura más.
   * Como función, la ofrece solo ante los errores que se arreglan así.
   */
  accion?: AccionDeAviso | ((error: unknown) => AccionDeAviso | undefined);
  /** Toast shown when a mutation succeeds. */
  successMessage?: string;
}

/**
 * `meta` de una consulta cuyo error se pinta en línea con `PanelError`:
 * `useQuery({ …, meta: META_ERROR_EN_LINEA })`. Un fallo, un aviso. El toast
 * global queda para mutaciones y para fallos sin superficie donde pintarse.
 */
export const META_ERROR_EN_LINEA = { silent: true } as const satisfies QueryFeedbackMeta;

/**
 * `errorDescription` de las escrituras con `expected_version`: un 409 es que
 * otra persona guardó antes, y eso es lo que hay que decir (el `detail` de la
 * API habla de versiones). Cualquier otro error, la descripción de siempre.
 */
export function descripcionDeConflicto(error: unknown): string | undefined {
  return error instanceof ApiError && error.status === 409
    ? "Alguien del equipo la cambió mientras la tenías abierta. Recarga para ver lo último."
    : undefined;
}

/**
 * Estados con mensaje propio al leer datos. El `detail` que manda la API para
 * ellos es técnico o genérico («Recurso no encontrado.», «La solicitud
 * contiene datos inválidos.»); lo que sirve es decir qué pasa en la pantalla.
 * El `detail` original no se pierde: va a `detalleTecnico`.
 */
const ESTADOS_CON_MENSAJE_PROPIO = new Set([403, 404, 422]);

/**
 * Mensaje humano, en castellano, para cualquier error lanzado.
 *
 * `uso` distingue leer de actuar. Al leer (`"consulta"`, por defecto) un 403,
 * 404 o 422 se cuentan con el mensaje de su estado; al actuar (`"accion"`, lo
 * que usan los avisos de mutación) se enseña el `detail` de la API, que ahí
 * explica qué falló de lo que el usuario acaba de pedir («Ya existe una regla
 * con ese nombre»).
 *
 * Nunca devuelve la ruta ni el código: eso es `detalleTecnico`.
 */
export function getErrorMessage(error: unknown, uso: "consulta" | "accion" = "consulta"): string {
  if (error instanceof ApiError) {
    // La consulta cancelada por tiempo no es «inténtalo en unos segundos»: su
    // `detail` dice lo que sí sirve, que es acotar los filtros.
    if (error.tipo === TIPO_CONSULTA_CANCELADA && error.message) return error.message;
    if (error.status >= 500) return mensajePorEstado(error.status);
    if (uso === "consulta" && ESTADOS_CON_MENSAJE_PROPIO.has(error.status)) return mensajePorEstado(error.status);
    return error.message || mensajePorEstado(error.status);
  }
  if (error instanceof Error) {
    if (esFalloDeRed(error)) return MENSAJE_SIN_CONEXION;
    return error.message || "Ocurrió un error inesperado.";
  }
  return "Ocurrió un error inesperado.";
}

/**
 * Lo que va al «Detalle técnico» plegado de `PanelError`: estado, método y
 * ruta, y el texto original de la API si no es el que ya se enseña. Es lo que
 * sirve para reportarlo a soporte, y por eso no va en el texto visible.
 * Devuelve `undefined` si no hay nada que añadir al mensaje humano.
 *
 * `visible` es el mensaje que se enseña, por si no es el de `getErrorMessage`:
 * el asistente pinta el del estado aunque la API mande un `detail`, y sin
 * decirlo aquí ese `detail` se daría por visto y no saldría en ningún sitio.
 */
export function detalleTecnico(error: unknown, visible: string = getErrorMessage(error)): string | undefined {
  if (error instanceof ApiError) {
    const partes = [String(error.status), error.ruta].filter(Boolean).join(" · ");
    const original = error.message && error.message !== visible ? error.message : null;
    return original ? `${partes} — ${original}` : partes;
  }
  if (error instanceof Error) {
    if (error.message && error.message !== visible) return error.message;
    return undefined;
  }
  if (typeof error === "string" && error.trim() !== "") return error;
  return undefined;
}

/** ¿El navegador reporta que la petición ni llegó a tener respuesta? */
function esFalloDeRed(error: Error): boolean {
  const mensaje = error.message.toLowerCase();
  return MENSAJES_DE_RED.some((fragmento) => mensaje.includes(fragmento));
}

/** Errors already resolved by a redirect (auth expiry) — no toast needed. */
function isAuthError(error: unknown): boolean {
  return error instanceof ApiError && error.status === 401;
}

/**
 * Mensajes con los que el navegador reporta que la conexión ni llegó a
 * establecerse. Varían por motor (Chrome/Firefox: "Failed to fetch" o
 * "NetworkError…", Safari: "Load failed", undici en Node: "fetch failed"), así
 * que no se puede depender de uno solo.
 */
const MENSAJES_DE_RED = ["failed to fetch", "networkerror", "load failed", "fetch failed"];

/**
 * `type` del 503 que la API devuelve cuando Postgres cancela una consulta por
 * `statement_timeout` (`TIPO_CONSULTA_CANCELADA` en `api/errors.py`). Es un
 * identificador del contrato de errores, no una URL que se pida.
 */
export const TIPO_CONSULTA_CANCELADA = "https://licitaciones-sap/errors/query-timeout";

/**
 * `type` del 429 con la IA apagada desde Ops (`TIPO_IA_APAGADA` en `api/errors.py`).
 * Su `detail` ya es el texto para enseñar, y no va de presupuesto como los demás 429.
 */
export const TIPO_IA_APAGADA = "https://licitaciones-sap/errors/ia-apagada";

/**
 * ¿El error significa "no hubo respuesta" en vez de "la respuesta fue que no"?
 *
 * La API corre en Render con spin-down (plan free, ver `render.yaml`): tras un
 * rato de inactividad la instancia está apagada y el primer request paga un
 * arranque en frío de decenas de segundos, que llega al frontend como un fallo
 * de red o como el 502/504 del proxy. Eso *sí* merece otro intento, porque el
 * servidor está literalmente en camino. Un 400/403/404/409 es una respuesta
 * deliberada del backend: repetirla da exactamente el mismo resultado, así que
 * reintentarla solo retrasa el mensaje de error.
 */
export function esErrorTransitorio(error: unknown): boolean {
  if (error instanceof ApiError) {
    // Una consulta que Postgres canceló por tiempo se cortaría otra vez en el
    // mismo punto: repetirla solo ocupa de nuevo una conexión del pool durante
    // todo el techo, cuatro veces, para acabar en el mismo error.
    if (error.tipo === TIPO_CONSULTA_CANCELADA) return false;
    // 429 queda fuera a propósito: es el rate-limit del middleware diciendo
    // "menos peticiones", y reintentar es lo contrario de obedecerlo.
    return error.status === 408 || error.status >= 500;
  }
  // Una petición cancelada (cambio de filtro, desmontaje) no es un fallo.
  if (esAborto(error)) return false;
  return error instanceof Error && esFalloDeRed(error);
}

/**
 * Un 500 con `type` lo contesta la propia API: está en pie y ha fallado, así que no hay arranque
 * en frío que esperar. Un reintento por si fue puntual; con los cuatro, el error tardaba 15 s en
 * verse. Sin `type` es el proxy de Next, que contesta 500 cuando la API no responde.
 */
export const haFalladoLaApi = (error: unknown) =>
  error instanceof ApiError && error.status === 500 && error.tipo !== undefined;

/** No llegó a contestar: lo que se cuenta es eso, y no lo que dijo. */
const sinRespuesta = (error: unknown) => esErrorTransitorio(error) && !haFalladoLaApi(error);

/** Reintentos máximos para un error transitorio (5 intentos en total). */
export const MAX_REINTENTOS_TRANSITORIOS = 4;
const RETRASO_BASE_MS = 1000;
/** Tope por reintento: el backoff crece, pero no hasta esperas absurdas. */
const RETRASO_MAX_MS = 8000;

/**
 * `retry` de React Query.
 *
 * `failureCount` llega en **0** en el primer fallo, no en 1: query-core evalúa
 * `retry(failureCount, error)` *antes* de incrementarlo (ver
 * `@tanstack/query-core/build/modern/retryer.js`, `createRetryer`). Es el mismo
 * índice que recibe `retrasoDeReintento`, así que los dos comparten origen y el
 * presupuesto de espera se puede sumar leyéndolos juntos.
 *
 * De ahí el `<` y no el `<=`: con el tope en 4 salen 4 reintentos (5 intentos
 * contando el original) y 1+2+4+8 = 15 s de espera. El `<=` que había aquí
 * dejaba pasar `failureCount` 0..4 — 5 reintentos y 23 s — o sea la mitad más
 * de spinner del que la política dice presupuestar antes de rendirse y avisar.
 */
export function debeReintentar(failureCount: number, error: unknown): boolean {
  return esErrorTransitorio(error) && failureCount < (haFalladoLaApi(error) ? 1 : MAX_REINTENTOS_TRANSITORIOS);
}

/**
 * `retryDelay` de React Query: backoff exponencial 1s → 2s → 4s → 8s (`intento`
 * empieza en 0, igual que el `failureCount` de `debeReintentar`). Suma 15s de
 * espera antes de darse por vencido, que es el orden de magnitud de un arranque
 * en frío sin ser una eternidad delante de una pantalla que no dice nada — por
 * eso existe la banda de reconexión.
 */
export function retrasoDeReintento(intento: number): number {
  return Math.min(RETRASO_BASE_MS * 2 ** intento, RETRASO_MAX_MS);
}

/**
 * Ventana en la que varios fallos se consideran **el mismo incidente**.
 *
 * Una pantalla dispara varias peticiones por carga. Con un toast por query
 * fallida, un arranque en frío pintaba una cascada de toasts rojos idénticos,
 * que es justo la lectura "la aplicación está rota" en vez de "el servidor
 * tardó en despertar". Se agrupan por causa y se colapsan en un único toast
 * (mismo `id` de Sonner ⇒ se actualiza en sitio, no se apila).
 */
const VENTANA_DE_AGRUPACION_MS = 4000;

interface IncidenteAbierto {
  /** Cuántas queries han fallado por esta misma causa dentro de la ventana. */
  veces: number;
  abiertoEn: number;
}

const incidentes = new Map<string, IncidenteAbierto>();

/**
 * Clave de agrupación. Dos 404 de endpoints distintos son dos problemas
 * distintos y siguen avisando por separado; en cambio todo lo que se queda sin
 * respuesta cae en el mismo cubo, porque en un arranque en frío la causa es una
 * sola por mucho que la reporten varias peticiones.
 */
function claveDeIncidente(error: unknown, titulo: string): string {
  if (sinRespuesta(error)) return `${titulo}|sin-respuesta`;
  if (error instanceof ApiError) return `${titulo}|api-${error.status}|${error.message}`;
  return `${titulo}|${getErrorMessage(error)}`;
}

/** Registra el fallo y devuelve cuántos van en la ventana vigente (>= 1). */
function registrarIncidente(clave: string): number {
  const ahora = Date.now();
  for (const [otraClave, incidente] of incidentes) {
    if (ahora - incidente.abiertoEn > VENTANA_DE_AGRUPACION_MS) incidentes.delete(otraClave);
  }
  const abierto = incidentes.get(clave);
  if (!abierto) {
    incidentes.set(clave, { veces: 1, abiertoEn: ahora });
    return 1;
  }
  abierto.veces += 1;
  return abierto.veces;
}

/**
 * Reinicia la agrupación. Solo para tests: en el navegador la ventana caduca
 * sola y el módulo vive lo que vive la pestaña.
 */
export function reiniciarAgrupacionDeAvisos(): void {
  incidentes.clear();
}

/**
 * Qué se le dice al usuario cuando el servidor no contestó.
 *
 * No promete nada: cuando este toast aparece los reintentos ya se agotaron. El
 * mensaje describe lo que pasó, no lo que va a pasar.
 */
function descripcionDeIncidente(error: unknown, veces: number): string {
  const base = sinRespuesta(error)
    ? "No hubo respuesta tras varios reintentos. Vuelve a intentarlo en unos segundos."
    : getErrorMessage(error);
  return veces > 1 ? `${base} (${veces} peticiones afectadas)` : base;
}

export function notifyQueryError(error: unknown, meta?: QueryFeedbackMeta): void {
  if (meta?.silent || isAuthError(error)) return;
  const titulo = meta?.errorTitle ?? (sinRespuesta(error) ? "El servidor no responde" : "Error al cargar datos");
  const clave = claveDeIncidente(error, titulo);
  toast.error(titulo, {
    // `id` estable por causa: Sonner reemplaza el toast existente en vez de
    // apilar uno nuevo, así que N fallos simultáneos son un aviso, no N.
    id: clave,
    description: descripcionDeIncidente(error, registrarIncidente(clave)),
  });
}

/**
 * Las mutaciones **no** se agrupan ni se reintentan: cada una es una acción que
 * el usuario pidió de una en una (y repetir un POST no es inocuo). El aviso
 * individual es aquí la respuesta correcta, no un problema de volumen. Salvo las
 * que también se piden en bloque (`meta.enBloque`): son un aviso, que dice cuántas han fallado.
 */
export function notifyMutationError(error: unknown, meta?: QueryFeedbackMeta): void {
  if (meta?.silent || isAuthError(error)) return;
  const accion = typeof meta?.accion === "function" ? meta.accion(error) : meta?.accion;
  const titulo = meta?.errorTitle ?? "La acción no se pudo completar";
  const motivo = meta?.errorDescription?.(error) ?? getErrorMessage(error, "accion");
  const veces = meta?.enBloque ? registrarIncidente(titulo) : 1;
  toast.error(titulo, {
    description: veces > 1 ? `${motivo} (${veces} peticiones afectadas)` : motivo,
    ...(meta?.enBloque && { id: titulo }),
    ...(accion && { action: accion, duration: 30_000 }),
  });
}

export function notifyMutationSuccess(meta?: QueryFeedbackMeta): void {
  if (meta?.successMessage) toast.success(meta.successMessage);
}

/**
 * La `MutationCache` que avisa de los fallos y éxitos de toda mutación. Vive
 * aquí, y no dentro de `crearQueryClient` (`components/providers.tsx`), para
 * que los tests monten **la misma** con `crearQueryClientDePrueba`
 * (`src/test/query-client.ts`): una prueba que renderiza sin ella no ve el
 * aviso que el usuario sí ve, y empuja a repetirlo a mano en el componente.
 */
export function crearMutationCache(): MutationCache {
  return new MutationCache({
    onError: (error, _vars, _ctx, mutation) =>
      notifyMutationError(error, mutation.meta as QueryFeedbackMeta | undefined),
    onSuccess: (_data, _vars, _ctx, mutation) => notifyMutationSuccess(mutation.meta as QueryFeedbackMeta | undefined),
  });
}
