"use client";

/**
 * Coste y margen de la oferta (`GET|PUT /pursuits/{id}/costes`, CU-44).
 *
 * El margen lo calcula la API: depende del precio de la oportunidad, del
 * presupuesto en base sin IVA y de los escenarios del mercado, y aquí solo hay
 * una parte de cada cosa.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, apiMutate, fetchWithAuth } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { organizacionResuelta, useActiveOrganizationId } from "@/hooks/use-organization";
import { invalidatePursuits } from "@/hooks/use-pursuits";
import { pursuitKeys } from "@/lib/query-keys";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { conOrganizacion } from "@/lib/utils";

export type CosteOferta = Schemas["CosteOferta"];

export function usePursuitCostes(pursuitId: number) {
  const organizationId = useActiveOrganizationId();
  return useQuery({
    queryKey: [...pursuitKeys.costes(pursuitId), organizationId],
    queryFn: ({ signal }) =>
      fetchWithAuth<CosteOferta>(conOrganizacion(`/api/v1/pursuits/${pursuitId}/costes`, organizationId), {
        signal,
      }),
    enabled: organizacionResuelta(organizationId),
    staleTime: 30_000,
    meta: META_ERROR_EN_LINEA,
  });
}

export function useGuardarCostes(pursuitId: number) {
  const queryClient = useQueryClient();
  const organizationId = useActiveOrganizationId();
  return useMutation({
    meta: {
      errorTitle: "No se pudo guardar el coste",
      errorDescription: (error: unknown) =>
        error instanceof ApiError && error.status === 409
          ? "La oportunidad cambió mientras editabas. Tus líneas siguen aquí: revisa y vuelve a guardar."
          : undefined,
    },
    mutationFn: (input: Schemas["CosteOfertaIn"]) =>
      apiMutate<CosteOferta>(
        "PUT",
        conOrganizacion(`/api/v1/pursuits/${pursuitId}/costes`, organizationId),
        input,
      ),
    onSuccess: (coste) => {
      queryClient.setQueryData([...pursuitKeys.costes(pursuitId), organizationId], coste);
      // Guardar sube la versión de la oportunidad: quien la edite después
      // necesita la nueva o recibirá un conflicto consigo mismo.
      return invalidatePursuits(queryClient, String(pursuitId));
    },
    onError: (error) => {
      if (error instanceof ApiError && error.status === 409) {
        void queryClient.invalidateQueries({ queryKey: pursuitKeys.costes(pursuitId) });
      }
    },
  });
}
