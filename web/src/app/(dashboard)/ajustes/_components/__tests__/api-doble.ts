import { vi } from "vitest";
import { callMethod, callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";

const clave = (llamada: readonly unknown[]) => `${callMethod(llamada)} ${callUrl(llamada).split("?")[0]}`;

/**
 * `fetch` doble de Ajustes: responde `[estado, cuerpo]` por «MÉTODO ruta», sin
 * la query, y 404 a lo demás. `respuestas` se puede cambiar después de montar y
 * `llamadas` devuelve lo que se envió a una clave.
 */
export function apiDoble(respuestas: Record<string, [status: number, cuerpo?: unknown]>) {
  const fetch = vi.fn((...llamada: unknown[]) => {
    const [status, cuerpo] = respuestas[clave(llamada)] ?? [404, {}];
    return Promise.resolve(status === 204 ? new Response(null, { status }) : jsonResponse(cuerpo, status));
  });
  vi.stubGlobal("fetch", fetch);
  const llamadas = (buscada: string) =>
    fetch.mock.calls
      .filter((llamada) => clave(llamada) === buscada)
      .map((llamada) => {
        const init = llamada[1] as RequestInit | undefined;
        return {
          url: callUrl(llamada),
          cuerpo: init?.body ? (JSON.parse(String(init.body)) as unknown) : undefined,
          cabeceras: init?.headers as Record<string, string> | undefined,
        };
      });
  return { respuestas, llamadas };
}

/** 403 de una operación sensible con la sesión antigua. */
export const REAUTENTICACION: [number, unknown] = [
  403,
  { type: "https://licitaciones-sap/errors/reauthentication-required", detail: "Reauthenticate" },
];
