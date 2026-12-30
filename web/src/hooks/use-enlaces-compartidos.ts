"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { organizacionResuelta, useActiveOrganizationId } from "@/hooks/use-organization";
import { apiMutate, fetchWithAuth } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { pursuitKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { conOrganizacion } from "@/lib/utils";

export type EnlaceCompartido = Schemas["EnlaceCompartidoOut"];
export type EnlaceCompartidoCreado = Schemas["EnlaceCompartidoCreado"];
export type EnlacesCompartidosResult = Schemas["EnlacesCompartidosResult"];

export function useEnlacesCompartidos(pursuitId: number, enabled: boolean) {
  const qc = useQueryClient();
  const organizationId = useActiveOrganizationId();
  const clave = [...pursuitKeys.enlacesCompartidos(pursuitId), organizationId] as const;

  const lista = useQuery({
    queryKey: clave,
    queryFn: ({ signal }) =>
      fetchWithAuth<EnlacesCompartidosResult>(
        conOrganizacion(`/api/v1/pursuits/${pursuitId}/enlaces-compartidos`, organizationId),
        { signal },
      ),
    enabled: enabled && organizacionResuelta(organizationId),
  });

  const crear = useMutation({
    meta: { errorTitle: "No se pudo crear el enlace compartido" },
    mutationFn: (etiqueta: string | null) =>
      apiMutate<EnlaceCompartidoCreado>(
        "POST",
        conOrganizacion(`/api/v1/pursuits/${pursuitId}/enlaces-compartidos`, organizationId),
        { etiqueta, dias_validez: 7 },
      ),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: clave });
      toast.success("Enlace de comité creado (válido 7 días, sin costes internos)");
    },
  });

  const revocar = useMutation({
    meta: { errorTitle: "No se pudo revocar el enlace" },
    mutationFn: (linkId: number) =>
      apiMutate(
        "DELETE",
        conOrganizacion(`/api/v1/pursuits/${pursuitId}/enlaces-compartidos/${linkId}`, organizationId),
      ),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: clave });
      toast.info("Enlace revocado");
    },
  });

  return { lista, crear, revocar };
}
