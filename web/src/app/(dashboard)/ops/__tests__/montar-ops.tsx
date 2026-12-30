import * as React from "react";
import { render } from "@testing-library/react";
import type { Mock } from "vitest";
import { SessionProvider } from "@/lib/auth";
import { respuestaDeContrato } from "@/test/contrato";
import { conProveedores } from "@/test/proveedores";
import { callUrl, respuesta, servir } from "@/test/respuesta-api";

export { escrituras } from "@/test/respuesta-api";

/** Una petición que no llega nunca: deja a quien la espera en «cargando». */
export const colgada = () => new Promise<Response>(() => {});
export const fallo = () => respuesta(500, { detail: "boom" });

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
  const fetchMock = servir((url, metodo) => {
    if (!url.startsWith("/api/v1/auth/me")) return contestar(url, metodo);
    return typeof admin === "string" ? colgada() : { ...respuestaDeContrato("/api/v1/auth/me"), is_admin: admin };
  });
  render(admin === undefined ? ui : <SessionProvider>{ui}</SessionProvider>, { wrapper: conProveedores() });
  return fetchMock;
}

/** Ruta y query de cada petición, sin el método. */
export const pedidas = (fetchMock: Mock<typeof fetch>) => fetchMock.mock.calls.map(callUrl);
