/**
 * Webhooks — entrega HMAC de eventos a sistemas externos: las conexiones de Equipo.
 *
 * Todos los tipos se derivan del esquema generado (`lib/api-types.ts`): un
 * campo que la API no envía deja de compilar aquí en vez de aparecer como
 * `undefined` en pantalla.
 */
"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "@/lib/toast";
import { ApiError, apiGet, apiMutate, fetchWithAuth } from "@/lib/api-client";
import { conOrganizacion } from "@/lib/utils";
import type {
  Schemas,
  WebhookCreate,
  WebhookCreateResponse,
  WebhookDelivery,
  WebhookOut,
  WebhookPingResult,
  WebhookUpdate,
} from "@/lib/api-types";
import { webhookKeys } from "@/lib/query-keys";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";

export type { WebhookDelivery, WebhookOut };
export type WebhookSecretRotated = Schemas["WebhookSecretRotated"];

const WEBHOOKS_KEY = webhookKeys.all;

// Las rutas por id llevan la organización del webhook (`conOrganizacion`):
// `require_organization` sin el parámetro mira la **personal**. Las mutaciones
// de la ficha no lo mandaban, así que desde /equipo, con un equipo activo,
// activar, probar o borrar un webhook del equipo daba 404. La fila sabe de qué
// organización es su webhook; es lo que se pasa.

/** Cuerpo del alta, tal y como lo declara la API. */
export type WebhookCreateInput = WebhookCreate;

/** Cuerpo de la edición; el `id` va en la ruta, no en el body. */
export type WebhookUpdateInput = WebhookUpdate & { id: number };

/** Tipos de evento válidos, servidos por el backend (la UI no los duplica). */
export function useWebhookEventTypes() {
  return useQuery({
    queryKey: webhookKeys.eventTypes,
    queryFn: () => apiGet("/api/v1/webhooks/event-types").then((response) => response.event_types),
    staleTime: 60 * 60_000,
  });
}

/** Las conexiones de una organización. La vista global del administrador es otra ruta (`/ops`). */
export function useWebhooksDeEquipo(organizationId: number) {
  return useQuery({
    queryKey: webhookKeys.deEquipo(organizationId),
    queryFn: () => fetchWithAuth<WebhookOut[]>(conOrganizacion("/api/v1/webhooks", organizationId)),
    meta: META_ERROR_EN_LINEA,
  });
}

export function useWebhookDeliveries(webhookId: number | null, organizationId?: number | null) {
  return useQuery({
    queryKey: webhookKeys.deliveries(webhookId),
    queryFn: () =>
      fetchWithAuth<WebhookDelivery[]>(conOrganizacion(`/api/v1/webhooks/${webhookId}/deliveries`, organizationId)),
    enabled: webhookId !== null,
    meta: META_ERROR_EN_LINEA,
  });
}

/**
 * Alta de webhook. La respuesta trae el `secret` **una sola vez**: no hay
 * endpoint que lo vuelva a exponer, así que quien consuma este hook tiene que
 * enseñarlo en ese momento o se pierde.
 */
export function useCreateWebhook() {
  const qc = useQueryClient();
  return useMutation<WebhookCreateResponse, unknown, WebhookCreateInput>({
    mutationFn: (input) => apiMutate<WebhookCreateResponse>("POST", "/api/v1/webhooks", input),
    // Se espera a la lista: quien la crea pasa a verla en cuanto esto resuelve.
    onSuccess: () => qc.invalidateQueries({ queryKey: WEBHOOKS_KEY }),
    meta: META_ERROR_EN_LINEA,
  });
}

export function useUpdateWebhook(organizationId?: number | null) {
  const qc = useQueryClient();
  return useMutation<WebhookOut, unknown, WebhookUpdateInput>({
    mutationFn: ({ id, ...patch }) =>
      apiMutate<WebhookOut>("PATCH", conOrganizacion(`/api/v1/webhooks/${id}`, organizationId), patch),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: WEBHOOKS_KEY });
    },
    meta: META_ERROR_EN_LINEA,
  });
}

export function useDeleteWebhook(organizationId?: number | null) {
  const qc = useQueryClient();
  return useMutation<void, unknown, number>({
    mutationFn: (id) => apiMutate<void>("DELETE", conOrganizacion(`/api/v1/webhooks/${id}`, organizationId)),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: WEBHOOKS_KEY });
      toast.success("Conexión quitada");
    },
    meta: { errorTitle: "No se pudo quitar la conexión" },
  });
}

/** Entrega de prueba. Devuelve el resultado real: que no llegue no es un error de la app, y lo dice quien llama. */
export function usePingWebhook(organizationId?: number | null) {
  const qc = useQueryClient();
  return useMutation<WebhookPingResult, unknown, number>({
    mutationFn: (id) =>
      apiMutate<WebhookPingResult>("POST", conOrganizacion(`/api/v1/webhooks/${id}/ping`, organizationId)),
    // Se espera a la lista: el resultado se lee junto al estado que deja la prueba.
    onSuccess: () => qc.invalidateQueries({ queryKey: WEBHOOKS_KEY }),
    meta: { errorTitle: "No se pudo mandar la prueba" },
  });
}

/**
 * Secret nuevo para un webhook (`POST /webhooks/{id}/rotate-secret`).
 *
 * Como en el alta, la respuesta trae el secret **una sola vez** y quien llama
 * tiene que enseñarlo en ese momento. El anterior deja de firmar en el acto:
 * no hay periodo de gracia, por eso la ficha pide confirmación antes.
 */
export function useRotateWebhookSecret(organizationId?: number | null) {
  const qc = useQueryClient();
  return useMutation<WebhookSecretRotated, unknown, number>({
    mutationFn: (id) =>
      apiMutate<WebhookSecretRotated>("POST", conOrganizacion(`/api/v1/webhooks/${id}/rotate-secret`, organizationId)),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: WEBHOOKS_KEY });
    },
    meta: { errorTitle: "No se pudo cambiar la clave" },
  });
}

/**
 * Reencola entregas fallidas (`POST …/deliveries/{id}/redeliver`, C2.4) y devuelve cuántas.
 *
 * La API responde 202: no reenvía en la petición, la marca para que el job de
 * reintentos la recoja. Por eso se dice «en cola» y no «entregada», y el
 * historial se vuelve a pedir para que lo refleje.
 */
export function useRedeliverWebhook(webhookId: number, organizationId?: number | null) {
  const qc = useQueryClient();
  return useMutation<number, unknown, readonly number[]>({
    mutationFn: async (entregas) => {
      let encoladas = 0;
      for (const id of entregas) {
        try {
          await apiMutate(
            "POST",
            conOrganizacion(`/api/v1/webhooks/${webhookId}/deliveries/${id}/redeliver`, organizationId),
          );
          encoladas += 1;
        } catch (error) {
          // 409: entre tanto ya llegó. Las demás siguen su camino.
          if (!(error instanceof ApiError && error.status === 409)) throw error;
        }
      }
      return encoladas;
    },
    meta: { errorTitle: "No se pudieron reenviar los avisos" },
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: webhookKeys.deliveries(webhookId) });
    },
  });
}
