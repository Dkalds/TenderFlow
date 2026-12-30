/** Lo que comparten los tests de hooks: una caché por test, `fetch` doblado y la organización activa. */
import { cleanup, renderHook } from "@testing-library/react";
import type { QueryClient, QueryKey } from "@tanstack/react-query";
import { type Mock, vi } from "vitest";
import type { Organization } from "@/hooks/use-organization";
import { useOrganizationStore } from "@/lib/organization-store";
import { conProveedores } from "@/test/proveedores";
import { crearQueryClientDePrueba } from "@/test/query-client";
import { callMethod, callUrl, jsonResponse } from "./fetch-call";

/** Una petición que no contesta nunca. */
export const SIN_RESPUESTA = new Promise<never>(() => undefined);

/** Lo que contesta la API: el cuerpo de un 200, una `Response` hecha o una promesa. Si lanza, no hay red. */
type Responder = (url: string, metodo: string, init?: RequestInit) => unknown;

/** Dobla `fetch`. Con `organizaciones`, `GET /organizations` las devuelve sin pasar por `responder`. */
export function servir(responder: Responder, organizaciones?: unknown): Mock<typeof fetch> {
  const fetchMock = vi.fn<typeof fetch>(async (...call) => {
    const url = callUrl(call);
    const esListado = organizaciones !== undefined && url === "/api/v1/organizations";
    const respuesta = await (esListado ? organizaciones : responder(url, callMethod(call), call[1]));
    return respuesta instanceof Response ? respuesta : jsonResponse(respuesta);
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

/** `MÉTODO /ruta?query` de cada petición, en orden; con `parte`, solo las que la llevan. */
export function pedidas(fetchMock: Mock<typeof fetch>, parte = ""): string[] {
  return fetchMock.mock.calls.map((call) => `${callMethod(call)} ${callUrl(call)}`).filter((p) => p.includes(parte));
}

/** Una petición de `pedidas` como ruta y query, para no depender del orden ni del escapado. */
export function partida(peticion: string): [ruta: string, query: Record<string, string>] {
  const [ruta, query] = peticion.split("?");
  return [ruta, Object.fromEntries(new URLSearchParams(query))];
}

/** Los cuerpos JSON de las peticiones con ese método, en orden. */
export function cuerpos(fetchMock: Mock<typeof fetch>, metodo: string): unknown[] {
  return fetchMock.mock.calls
    .filter((call) => callMethod(call) === metodo)
    .map((call) => JSON.parse(String(call[1]?.body)));
}

/** `renderHook` con los proveedores de la app sobre una caché que dura todo el test. */
export function montar<R, P>(
  hook: (props: P) => R,
  { client = crearQueryClientDePrueba(), initialProps }: { client?: QueryClient; initialProps?: P } = {},
) {
  return { client, ...renderHook(hook, { wrapper: conProveedores(client), initialProps }) };
}

/** Una mutación con sus variables, para las tablas de `it.each` donde cada hook tiene las suyas. */
export function lanzar<V>(mutacion: { mutateAsync: (variables: V) => Promise<unknown> }, variables: V) {
  return () => mutacion.mutateAsync(variables);
}

/** Siembra en la caché las claves que no estén, espera a la acción y devuelve las que dejó invalidadas. */
export async function invalidadasPor(
  client: QueryClient,
  claves: readonly QueryKey[],
  accion: () => unknown,
): Promise<QueryKey[]> {
  for (const clave of claves) client.setQueryData(clave, (previo: unknown) => previo ?? {});
  await accion();
  return claves.filter((clave) => client.getQueryState(clave)?.isInvalidated);
}

export function org(id: number, is_personal = false): Organization {
  return {
    id,
    is_personal,
    name: is_personal ? "Personal" : `Equipo ${id}`,
    role: "owner",
    created_at: "2026-09-01T10:00:00Z",
  };
}

/** La organización que ha elegido la persona (`null`: ninguna) y la última por defecto recordada. */
export function elegirOrganizacion(activeOrganizationId: number | null, ultimaPorDefecto?: number | null): void {
  useOrganizationStore.setState({ activeOrganizationId, ultimaPorDefecto });
}

/** Para el `afterEach`. Desmonta primero: un hook montado que recibe tarde `/organizations` ensuciaría el store. */
export function limpiar(): void {
  cleanup();
  elegirOrganizacion(null);
  vi.unstubAllGlobals();
  vi.clearAllMocks();
}
