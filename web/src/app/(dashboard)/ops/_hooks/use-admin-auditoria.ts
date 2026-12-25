"use client";

/**
 * Lo que han hecho los administradores de la plataforma (`GET /admin/auditoria`)
 * y la comprobación de que el registro no se ha alterado
 * (`GET /security/audit/verify`).
 *
 * La comprobación recorre el registro entero, que solo crece: se lanza a mano,
 * nunca al abrir la pantalla.
 */

import { useInfiniteQuery, useMutation } from "@tanstack/react-query";
import { apiGet } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { adminKeys } from "@/lib/query-keys";

export type AccionAdministracion = Schemas["AccionAdministracion"];

const PAGINA = 10;

export function useAuditoriaAdministracion() {
  const consulta = useInfiniteQuery({
    queryKey: adminKeys.auditoria,
    // Se escribe desde otras pestañas de `/ops`, desde `/competencia` y por
    // otros administradores: al volver a la vista se pide siempre.
    staleTime: 0,
    queryFn: ({ pageParam, signal }) =>
      apiGet("/api/v1/admin/auditoria", {
        params: { query: { limit: PAGINA, offset: pageParam } },
        signal,
      }),
    initialPageParam: 0,
    getNextPageParam: ({ offset, items, total }) =>
      items.length > 0 && offset + items.length < total ? offset + items.length : undefined,
    meta: META_ERROR_EN_LINEA,
  });
  // Una acción registrada entre dos páginas corre las demás un puesto, y la
  // última ya vista vuelve en la siguiente: se queda una sola vez.
  const vistas = new Map<number, AccionAdministracion>();
  for (const pagina of consulta.data?.pages ?? []) {
    for (const accion of pagina.items) vistas.set(accion.id, accion);
  }
  return { ...consulta, acciones: [...vistas.values()] };
}

export function useVerificarRegistro() {
  return useMutation({
    mutationFn: () => apiGet("/api/v1/security/audit/verify") as Promise<Schemas["AuditChainVerification"]>,
    meta: { errorTitle: "No se pudo comprobar el registro" },
  });
}
