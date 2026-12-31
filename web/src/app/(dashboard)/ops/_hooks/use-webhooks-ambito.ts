"use client";

import { useQuery } from "@tanstack/react-query";
import { fetchWithAuth } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { webhookKeys } from "@/lib/query-keys";

/** Un webhook de la lista global, con el nombre de su organización. */
export type WebhookAmpliado = Schemas["WebhookGlobalOut"];

/** Todos los webhooks de la instancia. Solo administradores; los de un equipo, en `useWebhooksDeEquipo`. */
export function useWebhooksGlobales() {
  return useQuery({
    queryKey: [...webhookKeys.all, "global"] as const,
    queryFn: () => fetchWithAuth<WebhookAmpliado[]>("/api/v1/webhooks/global"),
    meta: META_ERROR_EN_LINEA,
  });
}
