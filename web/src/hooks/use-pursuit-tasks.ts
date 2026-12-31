"use client";

/**
 * Tareas de una oportunidad (C6.1) — `GET|POST /pursuits/{id}/tasks` y
 * `PATCH|DELETE /pursuits/{id}/tasks/{task_id}`.
 *
 * Son el dato del que el backend **deriva** `next_action`: al crear, completar
 * o borrar una tarea, `services/pursuit_tasks.py` recalcula la próxima acción
 * de la oportunidad con la tarea abierta más urgente. Por eso las mutaciones
 * invalidan las tareas y el detalle de esa oportunidad, el listado del tablero
 * y la agenda —sin tocar la política de adjuntos, otras oportunidades ni el
 * listado de organizaciones.
 *
 * La organización viaja como parámetro igual que en `usePursuit`: el backend la
 * resuelve sola si se omite, pero resolvería la personal, que no es la que se
 * está mirando. Y por lo mismo la consulta espera a saber cuál es
 * (`organizacionResuelta`) en vez de preguntar antes de tiempo.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiMutate, fetchWithAuth } from "@/lib/api-client";
import { organizacionResuelta, useActiveOrganizationId } from "@/hooks/use-organization";
import type { Pursuit } from "@/hooks/use-pursuits";
import type { Schemas } from "@/lib/api-types";
import { pursuitKeys } from "@/lib/query-keys";
import { META_ERROR_EN_LINEA, type QueryFeedbackMeta } from "@/lib/query-feedback";
import { conOrganizacion } from "@/lib/utils";

export type PursuitTask = Schemas["PursuitTaskOut"];
export type PursuitTaskCreate = Schemas["PursuitTaskCreate"];
export type PursuitTaskPatch = Schemas["PursuitTaskPatch"];

/** Abierta = todavía cuenta como compromiso. Es el criterio del SQL. */
export function tareaAbierta(tarea: PursuitTask): boolean {
  return tarea.estado === "pendiente" || tarea.estado === "en_curso";
}

function rutaTareas(pursuitId: number | string, organizationId: number | null | undefined): string {
  return conOrganizacion(`/api/v1/pursuits/${encodeURIComponent(String(pursuitId))}/tasks`, organizationId);
}

function rutaTarea(pursuitId: number, taskId: number, organizationId: number | null | undefined): string {
  return conOrganizacion(`/api/v1/pursuits/${encodeURIComponent(String(pursuitId))}/tasks/${taskId}`, organizationId);
}

export function usePursuitTasks(pursuitId: number | null) {
  const organizationId = useActiveOrganizationId();
  return useQuery({
    queryKey: [...pursuitKeys.tasks(pursuitId ?? ""), organizationId],
    queryFn: ({ signal }) => fetchWithAuth<PursuitTask[]>(rutaTareas(pursuitId!, organizationId), { signal }),
    enabled: pursuitId != null && organizacionResuelta(organizationId),
    staleTime: 30_000,
    meta: META_ERROR_EN_LINEA,
  });
}

/**
 * La próxima acción de una oportunidad y de dónde sale: la primera tarea
 * abierta —la lista llega en el orden con que la API la deriva— o, sin ninguna,
 * el texto escrito a mano. `consulta.data` sin llegar es «todavía no se sabe».
 */
export function useProximaAccion(pursuit: Pick<Pursuit, "id" | "next_action" | "next_action_due">) {
  const consulta = usePursuitTasks(pursuit.id);
  const abiertas = consulta.data?.filter(tareaAbierta) ?? [];
  const tarea = abiertas.at(0);
  return {
    consulta,
    tarea,
    texto: tarea ? tarea.titulo : pursuit.next_action,
    vence: tarea ? tarea.vence : pursuit.next_action_due,
    /** Las tareas que tienen que acabar antes: mientras haya, no se puede completar. */
    previas: abiertas.filter((otra) => tarea?.dependencias?.includes(otra.id)),
  };
}

/**
 * Invalidación acotada tras crear o actualizar una tarea: refresca las tareas,
 * el kit y la ficha de la oportunidad afectada, el tablero, la agenda (donde
 * vive `next_action`) y la carga del equipo, sin tirar la política de adjuntos
 * ni `/organizations`.
 */
function invalidarTareas(queryClient: ReturnType<typeof useQueryClient>, pursuitId: number) {
  return Promise.all([
    queryClient.invalidateQueries({ queryKey: pursuitKeys.tasks(pursuitId) }),
    queryClient.invalidateQueries({ queryKey: pursuitKeys.kits(pursuitId) }),
    queryClient.invalidateQueries({ queryKey: pursuitKeys.detail(String(pursuitId)) }),
    queryClient.invalidateQueries({ queryKey: pursuitKeys.lists }),
    queryClient.invalidateQueries({ queryKey: pursuitKeys.agenda }),
    queryClient.invalidateQueries({ queryKey: pursuitKeys.direccionCargaTodas }),
    queryClient.invalidateQueries({ queryKey: pursuitKeys.pulsoTodos }),
  ]);
}

/**
 * Las mutaciones reciben la oportunidad **en la mutación**, no en el hook.
 *
 * Es el mismo motivo que en `useMoverPursuit`: la agenda completa la tarea de
 * la fila activa, y cuál es no se sabe hasta que el usuario pulsa. Ligar el id
 * al hook obligaría a montar uno por fila.
 */
export function useCrearTarea(meta?: QueryFeedbackMeta) {
  const queryClient = useQueryClient();
  const organizationId = useActiveOrganizationId();
  return useMutation({
    meta: { errorTitle: "No se pudo crear la tarea", ...meta },
    mutationFn: ({ pursuitId, ...input }: PursuitTaskCreate & { pursuitId: number }) =>
      apiMutate<PursuitTask>("POST", rutaTareas(pursuitId, organizationId), input),
    onSuccess: (_tarea, { pursuitId }) => invalidarTareas(queryClient, pursuitId),
  });
}

/**
 * Cambios sobre una tarea. `limpiar_*` viajan siempre en `false` salvo que se
 * pidan: el contrato usa `null` para «no tocar», así que sin esas dos banderas
 * no habría forma de distinguir «deja la fecha como está» de «quítasela».
 */
export function useActualizarTarea() {
  const queryClient = useQueryClient();
  const organizationId = useActiveOrganizationId();
  return useMutation({
    meta: { errorTitle: "No se pudo actualizar la tarea" },
    mutationFn: ({
      pursuitId,
      taskId,
      ...cambios
    }: Partial<PursuitTaskPatch> & { pursuitId: number; taskId: number }) =>
      apiMutate<PursuitTask>("PATCH", rutaTarea(pursuitId, taskId, organizationId), {
        limpiar_responsable: false,
        limpiar_vence: false,
        ...cambios,
      } satisfies PursuitTaskPatch),
    onSuccess: (_tarea, { pursuitId }) => invalidarTareas(queryClient, pursuitId),
  });
}
