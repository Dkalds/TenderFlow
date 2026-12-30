import * as React from "react";
import { render } from "@testing-library/react";
import { type Mock, vi } from "vitest";
import { callMethod, callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";
import { SessionProvider } from "@/lib/auth";
import { respuestaDeContrato } from "@/test/contrato";
import { conProveedores } from "@/test/proveedores";

/** Una petición que no llega nunca: deja a quien la espera en «cargando». */
export const colgada = () => new Promise<Response>(() => {});
export const fallo = () => jsonResponse({ detail: "boom" }, 500);

/**
 * Pinta una pieza de Ops con la API doblada en `fetch`: `contestar` da el cuerpo
 * de cada petición, o la `Response` entera si no es un 200. Con `admin` va además
 * dentro de la sesión, y `/auth/me` contesta ese rol.
 */
export function montarOps(
  ui: React.ReactElement,
  contestar: (url: string, metodo: string) => unknown,
  admin?: boolean | "sesión en vuelo",
): Mock<typeof fetch> {
  const fetchMock = vi.fn<typeof fetch>(async (...call) => {
    const url = callUrl(call);
    if (url.startsWith("/api/v1/auth/me")) {
      if (typeof admin === "string") return colgada();
      return jsonResponse({ ...respuestaDeContrato("/api/v1/auth/me"), is_admin: admin });
    }
    const cuerpo = await contestar(url, callMethod(call));
    return cuerpo instanceof Response ? cuerpo.clone() : jsonResponse(cuerpo);
  });
  vi.stubGlobal("fetch", fetchMock);
  render(admin === undefined ? ui : <SessionProvider>{ui}</SessionProvider>, { wrapper: conProveedores() });
  return fetchMock;
}

export const pedidas = (fetchMock: Mock<typeof fetch>) => fetchMock.mock.calls.map(callUrl);

/** Método, ruta y cuerpo de cada petición que no es un GET. */
export const escrituras = (fetchMock: Mock<typeof fetch>) =>
  fetchMock.mock.calls
    .filter((call) => callMethod(call) !== "GET")
    .map((call) => [callMethod(call), callUrl(call), call[1]?.body && JSON.parse(String(call[1].body))]);
