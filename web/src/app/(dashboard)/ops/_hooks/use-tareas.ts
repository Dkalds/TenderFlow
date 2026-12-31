"use client";

/**
 * Las tareas automáticas y las versiones servidas (`GET /admin/tareas`), y
 * lanzar una (`POST /admin/tareas/{workflow}/lanzar`).
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, apiGet, apiMutate } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { adminKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";

export type Tarea = Schemas["TareaAutomatica"];
export type Versiones = Schemas["VersionesServidas"];

/** GitHub tarda unos segundos en listar lo que se acaba de lanzar. */
const HASTA_QUE_SE_VE_MS = 10_000;

export function useTareas() {
  return useQuery({
    queryKey: adminKeys.tareas,
    queryFn: () => apiGet("/api/v1/admin/tareas"),
    staleTime: 60_000,
    refetchInterval: 5 * 60_000,
    // El fallo lo dice el panel: sin toast encima.
    meta: META_ERROR_EN_LINEA,
  });
}

export function useLanzarTarea() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (workflow: string) =>
      apiMutate<Schemas["TareaLanzada"]>("POST", `/api/v1/admin/tareas/${encodeURIComponent(workflow)}/lanzar`),
    onSuccess: (res) => {
      toast.success(res.detalle);
      setTimeout(() => void queryClient.invalidateQueries({ queryKey: adminKeys.tareas }), HASTA_QUE_SE_VE_MS);
    },
    meta: {
      errorTitle: "No se ha lanzado la tarea",
      // Lo que falló es GitHub, y el mensaje de siempre para un 5xx diría que es la API.
      errorDescription: (error: unknown) =>
        error instanceof ApiError && (error.status === 502 || error.status === 503) ? error.message : undefined,
    },
  });
}
