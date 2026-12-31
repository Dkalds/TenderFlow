/**
 * La API en los tests: `fetch` doblado y lectura de lo que se le pidió. El doble
 * lo retira `setup.ts` al acabar cada test.
 *
 * Las llamadas se leen con `callUrl` y `callMethod` porque llegan de dos formas:
 * `fetchWithAuth` y `apiMutate` pasan `(ruta, init)`; `apiGet`, un `Request` con
 * la URL absoluta.
 */
import { type Mock, vi } from "vitest";

/** Una `Response` real y no un literal: el cliente lee sus cabeceras y su cuerpo. Sin `cuerpo`, vacía (204). */
export function respuesta(status: number, cuerpo?: unknown): Response {
  if (cuerpo === undefined) return new Response(null, { status });
  return new Response(JSON.stringify(cuerpo), { status, headers: { "Content-Type": "application/json" } });
}

/** Ruta y query de la llamada, siempre relativa al origen. */
export function callUrl([entrada]: readonly unknown[]): string {
  const url = entrada instanceof Request ? entrada.url : String(entrada);
  if (!/^https?:\/\//.test(url)) return url;
  const { pathname, search } = new URL(url);
  return pathname + search;
}

/** Método HTTP en mayúsculas (`GET` cuando no se dice ninguno). */
export function callMethod([entrada, init]: readonly unknown[]): string {
  const { method = "GET" } = (entrada instanceof Request ? entrada : (init ?? {})) as RequestInit;
  return method.toUpperCase();
}

/** Modo de credenciales, para comprobar que la cookie de sesión viaja. */
export function callCredentials([entrada, init]: readonly unknown[]): string | undefined {
  return ((entrada instanceof Request ? entrada : init) as RequestInit | undefined)?.credentials;
}

/** Lo que contesta la API: el cuerpo de un 200, una `Response` hecha o una promesa. Si lanza, no hay red. */
type Responder = (url: string, metodo: string, init?: RequestInit) => unknown;

/** Dobla `fetch`. Con `organizaciones`, `GET /organizations` las devuelve sin pasar por `responder`. */
export function servir(responder: Responder, organizaciones?: unknown): Mock<typeof fetch> {
  const fetchMock = vi.fn<typeof fetch>(async (...call) => {
    const url = callUrl(call);
    const esListado = organizaciones !== undefined && url === "/api/v1/organizations";
    const contestado = await (esListado ? organizaciones : responder(url, callMethod(call), call[1]));
    // Una copia: el cuerpo de una `Response` solo se lee una vez, y la misma puede contestar a varias peticiones.
    return contestado instanceof Response ? contestado.clone() : respuesta(200, contestado);
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

/** Dobla `fetch` con esa respuesta en cada llamada. */
export const apiResponde = (status: number, cuerpo: unknown) => servir(() => respuesta(status, cuerpo));

/** `MÉTODO /ruta?query` de cada petición, en orden; con `parte`, solo las que la llevan. */
export function pedidas(fetchMock: Mock<typeof fetch>, parte = ""): string[] {
  return fetchMock.mock.calls.map((call) => `${callMethod(call)} ${callUrl(call)}`).filter((p) => p.includes(parte));
}

/** El cuerpo JSON que llevó la petición número `n`. */
export function cuerpoEnviado(fetchMock: Mock<typeof fetch>, n = 0): unknown {
  return JSON.parse(String(fetchMock.mock.calls[n][1]?.body));
}

/** Los cuerpos JSON de las peticiones con ese método, en orden. */
export function cuerpos(fetchMock: Mock<typeof fetch>, metodo: string): unknown[] {
  return fetchMock.mock.calls
    .filter((call) => callMethod(call) === metodo)
    .map((call) => JSON.parse(String(call[1]?.body)));
}

/** Método, ruta y cuerpo JSON de cada petición que no es un GET, en orden. */
export function escrituras(fetchMock: Mock<typeof fetch>) {
  return fetchMock.mock.calls
    .filter((call) => callMethod(call) !== "GET")
    .map((call) => [callMethod(call), callUrl(call), call[1]?.body && JSON.parse(String(call[1].body))]);
}

export type Contestacion = [status: number, cuerpo?: unknown];

/**
 * Dobla `fetch` con `[estado, cuerpo]` por «MÉTODO ruta», sin la query, y 404 a
 * lo demás; una función lo decide con el cuerpo que le llega. `respuestas` se puede
 * cambiar después de montar y `llamadas` devuelve lo que se envió a una clave.
 */
export function apiDoble(respuestas: Record<string, Contestacion | ((cuerpo: unknown) => Contestacion)>) {
  const fetchMock = servir((url, metodo, init) => {
    const contesta = respuestas[`${metodo} ${url.split("?")[0]}`] ?? [404, {}];
    return respuesta(
      ...(typeof contesta === "function" ? contesta(init?.body && JSON.parse(String(init.body))) : contesta),
    );
  });
  const llamadas = (clave: string) =>
    fetchMock.mock.calls
      .filter((call) => `${callMethod(call)} ${callUrl(call).split("?")[0]}` === clave)
      .map((call) => ({
        url: callUrl(call),
        cuerpo: call[1]?.body ? (JSON.parse(String(call[1].body)) as unknown) : undefined,
        cabeceras: call[1]?.headers as Record<string, string> | undefined,
      }));
  return { respuestas, llamadas };
}

/** 403 de una operación sensible con la sesión antigua. */
export const REAUTENTICACION: [number, unknown] = [
  403,
  { type: "https://licitaciones-sap/errors/reauthentication-required", detail: "Reauthenticate" },
];
