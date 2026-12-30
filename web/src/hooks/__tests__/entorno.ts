/**
 * Lo que comparten los tests de hooks: una caché por test, `fetch` doblado y la organización
 * activa. Importarlo ya deja cada test sin nada montado y sin organización elegida.
 */
import { cleanup, renderHook } from "@testing-library/react";
import type { QueryClient, QueryKey } from "@tanstack/react-query";
import { afterEach } from "vitest";
import type { Organization } from "@/hooks/use-organization";
import { useOrganizationStore } from "@/lib/organization-store";
import { conProveedores } from "@/test/proveedores";
import { crearQueryClientDePrueba } from "@/test/query-client";

export { cuerpos, pedidas, respuesta, servir } from "@/test/respuesta-api";

/** Una petición que no contesta nunca. */
export const SIN_RESPUESTA = new Promise<never>(() => undefined);

/** Una petición de `pedidas` como ruta y query, para no depender del orden ni del escapado. */
export function partida(peticion: string): [ruta: string, query: Record<string, string>] {
  const [ruta, query] = peticion.split("?");
  return [ruta, Object.fromEntries(new URLSearchParams(query))];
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

// Desmonta primero: un hook montado que recibe tarde `/organizations` ensuciaría el store.
afterEach(() => {
  cleanup();
  elegirOrganizacion(null);
});
