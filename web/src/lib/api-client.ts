/**
 * Typed API client generated from FastAPI's OpenAPI schema.
 *
 * Uses openapi-fetch for type-safe requests.
 * Types are generated via `npm run codegen` from /api/openapi.json.
 *
 * In development, Next.js proxies /api/* to the FastAPI backend (see next.config.ts).
 * In production, same-origin deployment means no proxy is needed.
 */

import createClient from "openapi-fetch";
import type { paths } from "@/generated/api";
import { origenApi } from "@/lib/runtime-config";

/**
 * Origen al que apunta el cliente tipado.
 *
 * En navegador se usa el propio origen y no la cadena vacía. `openapi-fetch`
 * no llama a `fetch(url, init)`: construye un `new Request(url, init)` y le
 * pasa el objeto. La implementación de `Request` de Node —la que corre bajo
 * jsdom en los tests— rechaza las URLs relativas (`TypeError: Failed to parse
 * URL from /api/v1/…`), así que con `baseUrl: ""` toda llamada por este
 * cliente reventaba en cuanto se ejercitaba desde un test. Al ser el mismo
 * origen, en el navegador la request resultante es idéntica a la relativa.
 */
function resolveBaseUrl(): string {
  if (typeof window !== "undefined") return window.location.origin;
  return origenApi();
}

/**
 * Base API client — all requests go through this.
 * Cookie-based auth (httpOnly) is handled automatically by the browser.
 */
const api = createClient<paths>({
  baseUrl: resolveBaseUrl(),
  /**
   * `openapi-fetch` captura `globalThis.fetch` una sola vez, al crear el
   * cliente. Como este módulo se evalúa al importarlo, esa captura ocurre
   * antes de que un test pueda sustituir el global, y el doble nunca se
   * usaba. Resolverlo en cada llamada mantiene el fetch global sustituible,
   * igual que en `fetchWithAuth` — sin cambiar nada en producción.
   */
  fetch: (request) => globalThis.fetch(request),
  credentials: "include",
  headers: {
    "Content-Type": "application/json",
  },
});

/**
 * Redirige a /login preservando el deep-link actual como `?redirect=`, igual
 * que el proxy de borde de Next (`web/src/proxy.ts`). No hace nada en SSR ni
 * si ya estamos en /login (evita un bucle de redirecciones y perder el destino).
 */
function redirectToLogin(): void {
  if (typeof window === "undefined") return;
  if (window.location.pathname === "/login") return;
  const destino = window.location.pathname + window.location.search;
  // El 401 cierra la sesión: recarga completa para tirar la caché de React Query
  // de la sesión caducada.
  window.location.href = `/login?redirect=${encodeURIComponent(destino)}`;
}

/**
 * Global middleware: redirect to login on 401 responses.
 * Centralizes auth expiry handling for all API calls via the typed client.
 */
api.use({
  onResponse({ response }) {
    if (response.status === 401 && typeof window !== "undefined") {
      redirectToLogin();
    }
    return undefined;
  },
});

/**
 * Helper to get CSRF token from cookie (set by the API on login).
 * Include this in mutation requests (POST/PUT/DELETE).
 */
export function getCsrfToken(): string | null {
  if (typeof document === "undefined") return null;
  const match = document.cookie.match(/(?:^|;\s*)csrf_token=([^;]*)/);
  return match ? decodeURIComponent(match[1]) : null;
}

/**
 * Fetch wrapper that includes CSRF token for mutations.
 */
/**
 * Rutas donde un 401 es la respuesta normal del flujo, no una sesión caducada.
 *
 * Sin esta distinción, escribir mal la contraseña disparaba el `window.
 * location.href = "/login"` de abajo: el navegador recargaba /login, el
 * componente se destruía antes de pintar nada y el usuario veía la pantalla
 * parpadear sin ningún mensaje. El `setError("Credenciales incorrectas")` del
 * formulario sí se ejecutaba — no llegaba a verse. Lo detectó el E2E al
 * comprobar que un intento fallido muestra el error.
 */
const RUTAS_CON_401_ESPERADO = ["/auth/login", "/auth/register", "/auth/totp/verify"];

function esRespuestaEsperada401(url: string): boolean {
  return RUTAS_CON_401_ESPERADO.some((ruta) => url.includes(ruta));
}

export async function apiMutate<T>(
  method: "POST" | "PUT" | "PATCH" | "DELETE",
  url: string,
  body?: unknown,
): Promise<T> {
  const csrf = getCsrfToken();
  const res = await fetch(url, {
    method,
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      ...(csrf ? { "X-CSRF-Token": csrf } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
  });

  if (!res.ok) {
    if (res.status === 401 && typeof window !== "undefined" && !esRespuestaEsperada401(url)) {
      redirectToLogin();
      throw new ApiError(401, "Session expired");
    }
    throw await errorDeRespuesta(res, method, url);
  }

  return readJsonBody<T>(res);
}

/**
 * Cuerpo de una respuesta correcta. Un 204 (los DELETE de la API) no trae
 * cuerpo, y `res.json()` sobre él revienta con «Unexpected end of JSON input»
 * justo después de que el borrado haya funcionado: la mutación caía en
 * `onError` con el dato ya borrado en el servidor.
 */
async function readJsonBody<T>(res: Response): Promise<T> {
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

/**
 * ¿El error es una petición cancelada con su `AbortSignal`, y no un fallo?
 *
 * React Query aborta el `signal` que entrega a cada `queryFn` cuando la
 * consulta se queda sin observadores con la petición en vuelo —un filtro que
 * cambia, una pantalla que se desmonta—, y `fetch` rechaza entonces con un
 * `DOMException` de nombre `AbortError`. Nadie falló: quien lo reciba no debe
 * avisar, ni reportar, ni reintentar. Se mira el nombre y no la clase porque
 * `DOMException` no hereda de `Error` en todos los motores.
 */
export function esAborto(error: unknown): boolean {
  return typeof error === "object" && error !== null && (error as { name?: unknown }).name === "AbortError";
}

/**
 * Lightweight fetch wrapper that uses the same auth pattern as the typed client.
 * Use this for dynamic URLs that can't use the typed openapi-fetch client.
 * 401 handling is done centrally here — no need to duplicate in callers.
 *
 * CSRF: si `options.method` es una mutación (POST/PUT/PATCH/DELETE), se
 * adjunta `X-CSRF-Token` igual que `apiMutate` — hasta 2026-08 cualquier
 * mutación enrutada por aquí viajaba sin token y el backend la rechazaba (o
 * peor: pasaba solo por autenticarse con API key en vez de cookie).
 *
 * Cancelación: `options.signal` llega tal cual a `fetch`. Las consultas de
 * React Query deben pasar el `signal` de su `queryFn`: sin él, una petición que
 * ya nadie espera —la del filtro anterior— sigue ocupando la API hasta el
 * final. Una cancelación se propaga siempre como `AbortError` (ver
 * {@link esAborto}), nunca como `ApiError`. No hay timeout por defecto a
 * propósito: los exports pueden tardar minutos.
 */
export async function fetchWithAuth<T>(url: string, options?: RequestInit): Promise<T> {
  return readJsonBody<T>(await pedir(url, options));
}

/** La respuesta de {@link fetchWithAuth}, sin leer su cuerpo. */
async function pedir(url: string, options?: RequestInit): Promise<Response> {
  const method = (options?.method ?? "GET").toUpperCase();
  const isMutation = method !== "GET" && method !== "HEAD";
  const csrf = isMutation ? getCsrfToken() : null;
  const res = await fetch(url, {
    credentials: "include",
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...(csrf ? { "X-CSRF-Token": csrf } : {}),
      ...(options?.headers ?? {}),
    },
  });

  if (!res.ok) {
    if (res.status === 401 && typeof window !== "undefined") {
      redirectToLogin();
    }
    const error = await errorDeRespuesta(res, method, url);
    // Si la cancelación llegó mientras se leía el cuerpo del error, esa lectura
    // se la ha tragado: se relanza ella y no un `ApiError(5xx)`, que se
    // reintentaría y acabaría en aviso por una respuesta que ya nadie quiere.
    options?.signal?.throwIfAborted();
    throw error;
  }

  return res;
}

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    /**
     * `type` del problem+json (RFC 7807) cuando la API lo manda. Distingue
     * errores con el mismo status que piden reacciones distintas: un 503 por
     * consulta cancelada no se reintenta y un 503 de arranque en frío sí
     * (ver `lib/query-feedback.ts`).
     */
    public tipo?: string,
    /**
     * Método y ruta de la petición que falló («GET /api/v1/empresas/8»), sin
     * query. No se enseña en el texto del error: va al «Detalle técnico»
     * plegado de `PanelError`, que es lo que sirve para reportarlo a soporte.
     */
    public ruta?: string,
    /** Segundos que la API pide esperar (`Retry-After`), si lo dice. */
    public esperaSegundos?: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

/**
 * Mensaje de reserva para un estado HTTP, cuando la respuesta de error no
 * trae un `detail` propio.
 *
 * Antes el respaldo era `API error: 404`, `Unknown error` o el `statusText`
 * del navegador («Service Unavailable»): inglés y jerga de desarrollador en el
 * texto que lee un comercial. Aquí hablan del efecto y de qué hacer, en
 * castellano y con tuteo.
 */
export function mensajePorEstado(status: number): string {
  if (status === 403) return "No tienes permiso para ver esto.";
  if (status === 404) return "No existe o ya no está disponible.";
  if (status === 408) return "La respuesta tardó demasiado. Vuelve a intentarlo.";
  if (status === 409) return "Otro cambio se ha cruzado con este. Recarga y vuelve a intentarlo.";
  if (status === 413) return "La petición es demasiado grande. Acota los filtros.";
  if (status === 422) return "Algún filtro no es válido; revísalo.";
  if (status === 429) return "Demasiadas peticiones seguidas. Espera unos segundos.";
  if (status >= 500) return "Error del servidor. Vuelve a intentarlo en unos segundos.";
  return "No se pudo completar la solicitud.";
}

/** Mensaje cuando la petición ni siquiera llegó a tener respuesta. */
export const MENSAJE_SIN_CONEXION = "Sin conexión. Vuelve a intentarlo.";

/** El `type` de un cuerpo problem+json, si lo trae y es texto. */
function tipoDeProblema(cuerpo: unknown): string | undefined {
  const tipo = typeof cuerpo === "object" && cuerpo !== null ? (cuerpo as { type?: unknown }).type : undefined;
  return typeof tipo === "string" ? tipo : undefined;
}

/**
 * El `detail` de un cuerpo problem+json, si lo trae y no está vacío. `title`
 * no se usa: es el nombre genérico del estado en inglés.
 */
function detalleDeProblema(cuerpo: unknown): string | undefined {
  const detalle = typeof cuerpo === "object" && cuerpo !== null ? (cuerpo as { detail?: unknown }).detail : undefined;
  return typeof detalle === "string" && detalle.trim() !== "" ? detalle : undefined;
}

/** Ruta de una URL, sin origen ni query: lo justo para identificar el endpoint. */
function rutaDe(url: string): string {
  try {
    return new URL(url, "http://ruta.invalid").pathname;
  } catch {
    return url.split("?")[0];
  }
}

/**
 * El `ApiError` de una respuesta fallida, con lo que la API dijo del fallo.
 *
 * La API responde `application/problem+json` (RFC 7807): `detail` es el
 * mensaje y `type` distingue fallos con el mismo estado. `title` es el genérico
 * en inglés («Not Found», «Too Many Requests»), y los cortes de middleware
 * (429, 413) solo traen ése: el respaldo es el mensaje en castellano de
 * `mensajePorEstado`, no `title` ni el `statusText` del navegador.
 *
 * Solo describe el fallo: ni lanza ni redirige. Qué hacer con un 401, o con
 * una cancelación que llega mientras se lee el cuerpo (esa lectura se la
 * traga), lo decide quien llama. Lo usan también los `fetch` crudos que no
 * pueden pasar por `fetchWithAuth`, como los streams de `lib/ask-stream.ts`.
 */
export async function errorDeRespuesta(res: Response, metodo: string, url: string): Promise<ApiError> {
  const cuerpo = await res.json().catch(() => ({}));
  return new ApiError(
    res.status,
    detalleDeProblema(cuerpo) ?? mensajePorEstado(res.status),
    tipoDeProblema(cuerpo),
    `${metodo} ${rutaDe(url)}`,
    // Ausente, cero o en forma de fecha: sin espera conocida.
    Number(res.headers.get("Retry-After")) || undefined,
  );
}

/**
 * {@link fetchWithAuth} para una respuesta que **no** es JSON (ZIP, CSV, PDF…).
 *
 * `fetchWithAuth` cierra con `res.json()`, así que un endpoint binario
 * —`GET /me/data` devuelve el ZIP del export RGPD— no puede pasar por él. Sin
 * este helper el único camino era un `fetch` crudo dentro de la página, que es
 * justo lo que prohíbe la regla `no-restricted-syntax` de `oxlint.config.ts`:
 * sin redirección a login en 401 y sin `ApiError` normalizado.
 *
 * No emite telemetría a propósito: las descargas de datos personales son un
 * derecho RGPD y no uso de producto (ver `lib/export.ts`, `descargarBlob`).
 */
export async function fetchBlobWithAuth(url: string, options?: RequestInit): Promise<Blob> {
  return (await pedir(url, options)).blob();
}

/**
 * Rutas GET del esquema generado. Es el conjunto de literales que la API
 * declara, así que un typo o un endpoint retirado no compila.
 */
export type ApiGetPath = keyof {
  [P in keyof paths as paths[P] extends { get: unknown } ? P : never]: paths[P];
};

/**
 * GET tipado contra el esquema OpenAPI generado.
 *
 * Por qué existe: hasta 2026-08 el cliente tipado (`api`, arriba) no tenía un
 * solo call site. Las ~90 llamadas iban por `fetchWithAuth` con URLs literales
 * y cerraban con `res.json() as Promise<T>` — un cast, no una validación. El
 * resultado es que `web/src/generated/api.d.ts` y el job de CI que lo custodia
 * contra drift no protegían ninguna línea de producto: un endpoint que cambia
 * de forma o de ruta compilaba igual y rompía en runtime.
 *
 * Con este helper la ruta se comprueba contra el esquema y el tipo de retorno
 * sale de él, en vez de escribirse a mano en el hook.
 *
 * Las llamadas con ruta dinámica (`/licitaciones/{id}`) siguen usando
 * `fetchWithAuth`; para esas, tipá el retorno con `components["schemas"][...]`
 * vía `@/lib/api-types`, nunca con una interfaz local.
 *
 * `init.signal` viaja en la `Request` que construye `openapi-fetch`: desde una
 * `queryFn`, pasa el `signal` de React Query igual que con `fetchWithAuth`.
 *
 * Migración por olas: `src/hooks/**` ya está migrado, y `useFilteredQuery`
 * deriva el tipo de la ruta (`ApiGetPath` o `urlApi`) igual que aquí; quedan
 * `fetchWithAuth<T>` sueltos en `src/app/**`, `src/components/**` y `src/lib/**`.
 */
export type ApiGetResult<P extends ApiGetPath> = paths[P] extends {
  get: { responses: { 200: { content: { "application/json": infer R } } } };
}
  ? R
  : never;

/**
 * URL concreta de una ruta GET del esquema: con sus `{param}` sustituidos y,
 * si hace falta, una query fija. El tipo recuerda la ruta, así que quien la
 * recibe (`useFilteredQuery`) deriva la respuesta con `ApiGetResult` igual que
 * si le hubieran pasado el literal. Solo la construye {@link urlApi}.
 */
export type UrlApi<P extends ApiGetPath> = string & { readonly __rutaApi: P };

/**
 * `urlApi("/api/v1/analytics/organos/{organo}", { organo })` →
 * `/api/v1/analytics/organos/Ayuntamiento%20de%20X`, tipada como esa ruta.
 */
export function urlApi<P extends ApiGetPath>(
  ruta: P,
  path: Record<string, string | number> = {},
  query: Record<string, string> = {},
): UrlApi<P> {
  const url = ruta.replace(/\{(\w+)\}/g, (_, nombre: string) => encodeURIComponent(String(path[nombre] ?? "")));
  const busqueda = new URLSearchParams(query).toString();
  return (busqueda ? `${url}?${busqueda}` : url) as UrlApi<P>;
}

/**
 * Valor admisible en un parámetro de query.
 *
 * `undefined` y `null` los descarta el serializador de `openapi-fetch`, así que
 * un filtro sin valor no llega a la URL: es el equivalente al `if (x) params.
 * set(...)` que hacían los hooks a mano.
 */
export type ApiQueryValue = string | number | boolean | readonly string[] | null | undefined;

export async function apiGet<P extends ApiGetPath>(
  path: P,
  init?: { params?: { query?: Record<string, ApiQueryValue> }; signal?: AbortSignal },
): Promise<ApiGetResult<P>> {
  const { data, error, response } = await (
    api.GET as unknown as (
      p: P,
      o?: Record<string, unknown>,
    ) => Promise<{ data?: unknown; error?: unknown; response: Response }>
  )(path, { params: init?.params, signal: init?.signal });

  if (error !== undefined || !response.ok) {
    throw new ApiError(
      response.status,
      detalleDeProblema(error) ?? mensajePorEstado(response.status),
      tipoDeProblema(error),
      `GET ${path}`,
    );
  }
  return data as ApiGetResult<P>;
}
