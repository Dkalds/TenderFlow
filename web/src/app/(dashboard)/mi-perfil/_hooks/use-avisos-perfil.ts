"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { cambiarActivaRegla, refrescarReglas } from "@/hooks/use-avisos";
import { organizacionResuelta, useActiveOrganizationId } from "@/hooks/use-organization";
import { apiGet, apiMutate } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { perfilKeys } from "@/lib/query-keys";
import { conOrganizacion } from "@/lib/utils";

/** Lo que los ajustes de hoy habrían mandado en dos semanas, y los plazos de las dos que vienen. */
export function useRepaso() {
  const organizationId = useActiveOrganizationId();
  return useQuery({
    queryKey: perfilKeys.repaso(organizationId),
    queryFn: ({ signal }) =>
      apiGet("/api/v1/me/notification-preferences/repaso", {
        params: { query: { organization_id: organizationId ?? undefined } },
        signal,
      }),
    enabled: organizacionResuelta(organizationId),
    meta: META_ERROR_EN_LINEA,
  });
}

/** «Enviarme uno de prueba»: un resumen con lo último que era para ti. */
export function useResumenDePrueba() {
  const organizationId = useActiveOrganizationId();
  return useMutation({
    mutationFn: () =>
      apiMutate<Schemas["PruebaDeResumen"]>(
        "POST",
        conOrganizacion("/api/v1/me/notification-preferences/prueba", organizationId),
      ),
    meta: META_ERROR_EN_LINEA,
  });
}

/** Encender o apagar una alerta propia sin abrir su ficha. */
export function useAlternarAlerta() {
  const queryClient = useQueryClient();
  const organizationId = useActiveOrganizationId();
  return useMutation({
    mutationFn: ({ id, activa }: { id: number; activa: boolean }) => cambiarActivaRegla(id, activa, organizationId),
    onSettled: () => refrescarReglas(queryClient),
    meta: { errorTitle: "No se pudo cambiar la alerta" },
  });
}
