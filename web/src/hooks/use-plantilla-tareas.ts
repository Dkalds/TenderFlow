"use client";

/**
 * F4.6 — plantilla de tareas que se crean al pasar una oportunidad a
 * «preparando oferta». Cualquier miembro la ve; `puede_editar` (del backend)
 * dice si además la cambia, así que la pantalla no ofrece un formulario que
 * acabe en 403.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiMutate, fetchWithAuth } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { organizationKeys } from "@/lib/query-keys";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";

export type PlantillaTareas = Schemas["PlantillaTareasOut"];
export type TareaPlantilla = Schemas["TareaPlantilla"];

export function usePlantillaTareas(organizationId: number | null) {
  return useQuery({
    queryKey: organizationKeys.plantillaTareas(organizationId),
    queryFn: () => fetchWithAuth<PlantillaTareas>(`/api/v1/organizations/${organizationId}/plantilla-tareas`),
    enabled: organizationId != null,
    meta: META_ERROR_EN_LINEA,
  });
}

export function useGuardarPlantillaTareas(organizationId: number | null) {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { errorTitle: "No se pudo guardar la plantilla de tareas" },
    mutationFn: (tareas: TareaPlantilla[]) =>
      apiMutate<PlantillaTareas>("PUT", `/api/v1/organizations/${organizationId}/plantilla-tareas`, { tareas }),
    onSuccess: (plantilla) => {
      queryClient.setQueryData(organizationKeys.plantillaTareas(organizationId), plantilla);
    },
  });
}
