"use client";

/**
 * Los dos ámbitos desde los que hoy se listan webhooks (S4.2).
 *
 * Un webhook dejó de ser un recurso de instancia: pertenece a una organización.
 * De ahí dos consultas y no una — la del equipo (`/equipo`) y la global de
 * administrador (`/ops`)—, cada una con su clave de caché, porque comparten
 * ruta base pero no conjunto de filas.
 */

import { useQuery } from "@tanstack/react-query";
import { organizacionResuelta, type OrganizacionActiva } from "@/hooks/use-organization";
import { type WebhookOut } from "@/hooks/use-webhooks";
import { fetchWithAuth } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { webhookKeys } from "@/lib/query-keys";

/** Un webhook de cualquiera de las dos listas; solo la global rellena `organization_name`. */
export type WebhookAmpliado = Schemas["WebhookGlobalOut"];

/**
 * Webhooks de una organización (los que gestiona un equipo desde `/equipo`).
 *
 * Sin organización activa (`null`) sí se pide: es la lista sin ámbito. Lo que
 * no se hace es pedirla antes de saber cuál es, porque entonces la pestaña
 * enseñaría la lista personal medio segundo antes que la del equipo.
 */
export function useWebhooksDeEquipo(organizationId: OrganizacionActiva) {
  return useQuery({
    queryKey: [...webhookKeys.all, "organizacion", organizationId] as const,
    queryFn: () =>
      fetchWithAuth<WebhookOut[]>(
        organizationId == null
          ? "/api/v1/webhooks"
          : `/api/v1/webhooks?organization_id=${organizationId}`,
      ),
    enabled: organizacionResuelta(organizationId),
    // Mismo motivo que la global: el error ya lo dice `Listado` en su sitio.
    meta: META_ERROR_EN_LINEA,
  });
}

/** Todos los webhooks de la instancia. Solo administradores; vista de `/ops`. */
export function useWebhooksGlobales() {
  return useQuery({
    queryKey: [...webhookKeys.all, "global"] as const,
    queryFn: () => fetchWithAuth<WebhookAmpliado[]>("/api/v1/webhooks/global"),
    // `Listado` ya pinta el fallo en su sitio (`role="alert"`). El toast global
    // lo duplicaba, y para quien no es administrador —el 403 esperado de esta
    // ruta— era un error rojo por visitar una vista que solo puede leer.
    meta: META_ERROR_EN_LINEA,
  });
}
