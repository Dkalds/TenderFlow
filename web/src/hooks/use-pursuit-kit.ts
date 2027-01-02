"use client";

/**
 * F2.3 — kit de presentación de una oportunidad.
 *
 * Las tres operaciones devuelven el kit **entero**: el checklist es
 * colaborativo, y la respuesta de un marcado trae también lo que otros han
 * marcado o asignado desde que se cargó. Por eso las mutaciones siembran la
 * caché con la respuesta en vez de invalidar y volver a pedir.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiMutate, fetchWithAuth } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { organizacionResuelta, useActiveOrganizationId, type OrganizacionActiva } from "@/hooks/use-organization";
import { pursuitKeys } from "@/lib/query-keys";
import { registrarEvento, tramoDeItems } from "@/lib/analytics";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { conOrganizacion } from "@/lib/utils";

export type KitPresentacion = Schemas["KitPresentacion"];
export type ItemKit = Schemas["ItemKit"];

function kitUrl(pursuitId: number, organizationId: OrganizacionActiva, sufijo = ""): string {
  const query = organizationId != null ? `?organization_id=${organizationId}` : "";
  return `/api/v1/pursuits/${encodeURIComponent(String(pursuitId))}/kit${sufijo}${query}`;
}

export function usePursuitKit(pursuitId: number) {
  const organizationId = useActiveOrganizationId();
  return useQuery({
    queryKey: pursuitKeys.kit(pursuitId, organizationId),
    queryFn: () => fetchWithAuth<KitPresentacion>(kitUrl(pursuitId, organizationId)),
    // El kit es de un expediente de la organización activa: pedirlo antes de
    // saber cuál es lo busca en la personal y responde 404.
    enabled: organizacionResuelta(organizationId),
    staleTime: 30_000,
    meta: META_ERROR_EN_LINEA,
  });
}

/**
 * Adopción: ¿se abre el kit, y con cuántos documentos? Una vez por montaje y
 * no en la `queryFn`: cada refetch en segundo plano contaría como una apertura.
 * En tramos: el tamaño exacto no aporta, y un kit vacío es un fallo de
 * extracción que hay que poder ver.
 */
export function registrarKitAbierto(kit: KitPresentacion): void {
  registrarEvento("kit_abierto", { items: tramoDeItems(kit.items?.length ?? 0) });
}

/** Documentos listos / total, por sobre. Función pura para poder probarla. */
export function resumenKit(kit: KitPresentacion | undefined): { listos: number; total: number } {
  const items = kit?.items ?? [];
  return { listos: items.filter((item) => item.listo).length, total: items.length };
}

/** `activa`: con `false` no pide el control, solo lee lo que otro ya haya pedido. */
export function useControlOferta(pursuitId: number, activa = true) {
  const organizationId = useActiveOrganizationId();
  const cliente = useQueryClient();
  const queryKey = pursuitKeys.controlOferta(pursuitId, organizationId);
  const url = kitUrl(pursuitId, organizationId, "/control");
  const consulta = useQuery({
    queryKey,
    queryFn: () => fetchWithAuth<Schemas["ControlOferta"]>(url),
    enabled: activa && organizacionResuelta(organizationId),
    // Mientras se revisa un documento, el resultado llega sin que nadie toque la pantalla.
    refetchInterval: (query) =>
      query.state.data?.adjuntos.some((adjunto) => adjunto.documento?.estado === "pendiente") ? 4_000 : false,
    meta: META_ERROR_EN_LINEA,
  });
  const guardar = useMutation({
    mutationFn: (datos: Schemas["GuardarRevision"]) => apiMutate<Schemas["ControlOferta"]>("PUT", url, datos),
    meta: META_ERROR_EN_LINEA,
    onSuccess: (control) => {
      cliente.setQueryData(queryKey, control);
      void cliente.invalidateQueries({ queryKey: pursuitKeys.direccionTodos });
    },
  });
  return { consulta, guardar };
}

/** Pide revisar un adjunto contra su pliego; el resultado sale en el control de la oferta. */
export function useRevisarDocumento(pursuitId: number) {
  const organizationId = useActiveOrganizationId();
  const cliente = useQueryClient();
  return useMutation({
    meta: { errorTitle: "No se pudo pedir la revisión" },
    mutationFn: ({ attachmentId, ...datos }: Schemas["RevisarDocumentoIn"] & { attachmentId: number }) =>
      apiMutate<Schemas["RevisionDocumento"]>(
        "POST",
        conOrganizacion(`/api/v1/pursuits/adjuntos/${attachmentId}/revision`, organizationId),
        datos,
      ),
    onSuccess: () => cliente.invalidateQueries({ queryKey: pursuitKeys.controlOferta(pursuitId, organizationId) }),
  });
}

export function useMarcarKitItem(pursuitId: number) {
  const queryClient = useQueryClient();
  const organizationId = useActiveOrganizationId();
  return useMutation({
    meta: { errorTitle: "No se pudo marcar el documento" },
    mutationFn: (input: Schemas["KitItemBody"]) =>
      apiMutate<KitPresentacion>("POST", kitUrl(pursuitId, organizationId), input),
    onSuccess: (kit) => {
      queryClient.setQueryData(pursuitKeys.kit(pursuitId, organizationId), kit);
      void queryClient.invalidateQueries({ queryKey: pursuitKeys.controlOferta(pursuitId, organizationId) });
    },
    onError: () => void queryClient.invalidateQueries({ queryKey: pursuitKeys.kit(pursuitId, organizationId) }),
  });
}

export function useAsignarKitItem(pursuitId: number) {
  const queryClient = useQueryClient();
  const organizationId = useActiveOrganizationId();
  return useMutation({
    meta: { errorTitle: "No se pudo asignar el documento" },
    mutationFn: (input: Schemas["KitResponsableBody"]) =>
      apiMutate<KitPresentacion>("POST", kitUrl(pursuitId, organizationId, "/responsable"), input),
    onSuccess: (kit) => {
      queryClient.setQueryData(pursuitKeys.kit(pursuitId, organizationId), kit);
      // Asignar crea (o reasigna) una tarea, y la tarea mueve la próxima
      // acción de la oportunidad: la pestaña de tareas, el detalle, el tablero,
      // la agenda, la carga del equipo y el feed de actividad la leen.
      void queryClient.invalidateQueries({ queryKey: pursuitKeys.detail(String(pursuitId)) });
      void queryClient.invalidateQueries({ queryKey: pursuitKeys.tasks(pursuitId) });
      void queryClient.invalidateQueries({ queryKey: pursuitKeys.lists });
      void queryClient.invalidateQueries({ queryKey: pursuitKeys.agenda });
      void queryClient.invalidateQueries({ queryKey: pursuitKeys.direccionCargaTodas });
      void queryClient.invalidateQueries({ queryKey: pursuitKeys.actividadTodas });
    },
  });
}
