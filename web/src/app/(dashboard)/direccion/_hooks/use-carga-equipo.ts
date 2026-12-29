"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { organizacionResuelta, type OrganizacionActiva } from "@/hooks/use-organization";
import { apiGet, apiMutate } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { pursuitKeys } from "@/lib/query-keys";

/** Carga del equipo (`GET /pursuits/direccion/carga`): los recuentos los da el backend. */
export function useCargaEquipo(
  organizationId: OrganizacionActiva,
  oferta?: { simular_persona: number; simular_horas: number; simular_cierre: string } | null,
) {
  const clave = pursuitKeys.direccionCarga(organizationId);
  return useQuery({
    queryKey: oferta ? [...clave, oferta] : clave,
    queryFn: () =>
      apiGet("/api/v1/pursuits/direccion/carga", {
        params: { query: { organization_id: organizationId ?? undefined, ...oferta } },
      }),
    enabled: organizacionResuelta(organizationId) && oferta !== null,
    retry: false,
    meta: META_ERROR_EN_LINEA,
  });
}

export function useGuardarDisponibilidad(organizationId: number) {
  const cliente = useQueryClient();
  return useMutation({
    meta: { errorTitle: "No se pudo guardar la disponibilidad" },
    mutationFn: (datos: Schemas["Disponibilidad"]) =>
      apiMutate<Schemas["Disponibilidad"]>(
        "PUT",
        `/api/v1/pursuits/direccion/carga?organization_id=${organizationId}`,
        datos,
      ),
    onSuccess: () => cliente.invalidateQueries({ queryKey: pursuitKeys.direccionCargaTodas }),
  });
}
