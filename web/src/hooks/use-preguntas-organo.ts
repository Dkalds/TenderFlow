"use client";

/**
 * CU-48 — preguntas al órgano de una oportunidad.
 *
 * Leer la lista obliga a la API a contrastar el pliego entero, así que las
 * escrituras devuelven solo **su** pregunta y se coloca en la lista ya cargada
 * en vez de volver a pedirla.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiMutate, fetchWithAuth } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import {
  organizacionResuelta,
  useActiveOrganizationId,
  type OrganizacionActiva,
} from "@/hooks/use-organization";
import { pursuitKeys } from "@/lib/query-keys";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";

export type PreguntasOrgano = Schemas["PreguntasOrgano"];
export type PreguntaOrgano = Schemas["PreguntaOrgano"];
export type DudaPliego = Schemas["DudaPliego"];
export type CitaDuda = Schemas["CitaDuda"];
export type CambiosPregunta = Schemas["CambiosPregunta"];

function rutaPreguntas(pursuitId: number, organizationId: OrganizacionActiva, clave?: string): string {
  const query = organizationId != null ? `?organization_id=${organizationId}` : "";
  const sufijo = clave ? `/${encodeURIComponent(clave)}` : "";
  return `/api/v1/pursuits/${encodeURIComponent(String(pursuitId))}/preguntas${sufijo}${query}`;
}

export function usePreguntasOrgano(pursuitId: number) {
  const organizationId = useActiveOrganizationId();
  return useQuery({
    queryKey: pursuitKeys.preguntas(pursuitId, organizationId),
    queryFn: () => fetchWithAuth<PreguntasOrgano>(rutaPreguntas(pursuitId, organizationId)),
    enabled: organizacionResuelta(organizationId),
    staleTime: 30_000,
    meta: META_ERROR_EN_LINEA,
  });
}

/** La lista con `pregunta` en su sitio; si nació de una propuesta, esta deja de estarlo. */
function conPregunta(datos: PreguntasOrgano, pregunta: PreguntaOrgano): PreguntasOrgano {
  const preguntas = datos.preguntas ?? [];
  const esta = ({ clave }: { clave: string }) => clave === pregunta.clave;
  return {
    ...datos,
    preguntas: preguntas.some(esta)
      ? preguntas.map((otra) => (esta(otra) ? pregunta : otra))
      : [...preguntas, pregunta],
    propuestas: (datos.propuestas ?? []).filter((propuesta) => !esta(propuesta)),
  };
}

/** Lo común a las dos escrituras: colocar la pregunta y refrescar quien lee el historial. */
function useSembrar(pursuitId: number) {
  const queryClient = useQueryClient();
  const organizationId = useActiveOrganizationId();
  return {
    organizationId,
    sembrar: (pregunta: PreguntaOrgano) => {
      queryClient.setQueryData<PreguntasOrgano>(
        pursuitKeys.preguntas(pursuitId, organizationId),
        (datos) => datos && conPregunta(datos, pregunta),
      );
      void queryClient.invalidateQueries({ queryKey: pursuitKeys.detail(String(pursuitId)) });
      void queryClient.invalidateQueries({ queryKey: pursuitKeys.actividadTodas });
    },
  };
}

/** Anota una duda propia, o adopta o descarta una propuesta. */
export function useCrearPregunta(pursuitId: number) {
  const { organizationId, sembrar } = useSembrar(pursuitId);
  return useMutation({
    meta: { errorTitle: "No se pudo guardar la pregunta" },
    mutationFn: (input: Partial<Schemas["PreguntaOrganoCrear"]>) =>
      apiMutate<PreguntaOrgano>("POST", rutaPreguntas(pursuitId, organizationId), input),
    onSuccess: sembrar,
  });
}

/** Corrige una pregunta o registra su envío, su respuesta o su descarte. */
export function useCambiarPregunta(pursuitId: number) {
  const { organizationId, sembrar } = useSembrar(pursuitId);
  return useMutation({
    meta: { errorTitle: "No se pudo actualizar la pregunta" },
    mutationFn: ({ clave, cambios }: { clave: string; cambios: CambiosPregunta }) =>
      apiMutate<PreguntaOrgano>("PATCH", rutaPreguntas(pursuitId, organizationId, clave), cambios),
    onSuccess: sembrar,
  });
}

/** Los borradores en un solo texto numerado, para pegarlo o descargarlo. */
export function textoDeBorradores(preguntas: readonly PreguntaOrgano[]): string {
  const borradores = preguntas.filter((pregunta) => pregunta.estado === "borrador");
  if (borradores.length === 1) return borradores[0].texto;
  return borradores.map((pregunta, i) => `${i + 1}. ${pregunta.texto}`).join("\n\n");
}
