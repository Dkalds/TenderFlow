"use client";

/**
 * CU-49 — las obligaciones de un contrato ganado y sus revisiones.
 *
 * Las tres escrituras devuelven la lista entera recalculada por la API: se pone
 * en la caché tal cual y se invalida la raíz `pursuits`, porque fechar una
 * revisión crea o mueve una tarea que leen la agenda y el tablero.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { organizacionResuelta, useActiveOrganizationId } from "@/hooks/use-organization";
import { apiMutate, fetchWithAuth } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { pursuitKeys } from "@/lib/query-keys";

export type ObligacionesContrato = Schemas["ObligacionesContrato"];
export type Obligacion = Schemas["ObligacionContrato"];
export type Revision = Schemas["RevisionObligacion"];
export type ObligacionNueva = Schemas["ObligacionNueva"];
export type ObligacionCambio = Schemas["ObligacionCambio"];
export type RevisionNueva = Schemas["RevisionNueva"];

function ruta(carteraId: number, organizationId: number | null | undefined, resto = ""): string {
  const query = organizationId != null ? `?organization_id=${organizationId}` : "";
  return `/api/v1/pursuits/cartera/${carteraId}/obligaciones${resto}${query}`;
}

export function useObligaciones(carteraId: number) {
  const organizationId = useActiveOrganizationId();
  return useQuery({
    queryKey: pursuitKeys.carteraObligaciones(carteraId, organizationId),
    queryFn: () => fetchWithAuth<ObligacionesContrato>(ruta(carteraId, organizationId)),
    enabled: organizacionResuelta(organizationId),
    staleTime: 60_000,
    meta: META_ERROR_EN_LINEA,
  });
}

function useEscritura<T>(
  carteraId: number,
  errorTitle: string,
  pedir: (organizationId: number | null | undefined, datos: T) => Promise<ObligacionesContrato>,
) {
  const queryClient = useQueryClient();
  const organizationId = useActiveOrganizationId();
  return useMutation({
    meta: { errorTitle },
    mutationFn: (datos: T) => pedir(organizationId, datos),
    onSuccess: (respuesta) => {
      queryClient.setQueryData(
        pursuitKeys.carteraObligaciones(carteraId, organizationId),
        respuesta,
      );
      return queryClient.invalidateQueries({ queryKey: pursuitKeys.all });
    },
  });
}

/** Añadir a mano una obligación que la ficha del pliego no leyó. */
export function useAnadirObligacion(carteraId: number) {
  return useEscritura(
    carteraId,
    "No se pudo añadir la obligación",
    (organizationId, datos: ObligacionNueva) =>
      apiMutate<ObligacionesContrato>("POST", ruta(carteraId, organizationId), datos),
  );
}

/** Aceptar, descartar, recuperar o fechar la próxima revisión. */
export function useCambiarObligacion(carteraId: number) {
  return useEscritura(
    carteraId,
    "No se pudo cambiar la obligación",
    (organizationId, { clave, ...cambio }: ObligacionCambio & { clave: string }) =>
      apiMutate<ObligacionesContrato>(
        "PATCH",
        ruta(carteraId, organizationId, `/${encodeURIComponent(clave)}`),
        cambio,
      ),
  );
}

/** Registrar una revisión, o corregir otra si lleva `corrige`. */
export function useRegistrarRevision(carteraId: number) {
  return useEscritura(
    carteraId,
    "No se pudo registrar la revisión",
    (organizationId, { clave, ...revision }: RevisionNueva & { clave: string }) =>
      apiMutate<ObligacionesContrato>(
        "POST",
        ruta(carteraId, organizationId, `/${encodeURIComponent(clave)}/revisiones`),
        revision,
      ),
  );
}
