"use client";

/**
 * Biblioteca de documentos de la organización (CU-45).
 *
 * `GET|POST /organizations/{id}/documentos`, `PATCH|DELETE …/{documento_id}`,
 * `GET …/{documento_id}/enlace` y `POST /pursuits/{id}/adjuntos/desde-biblioteca`.
 *
 * Subida y descarga siguen a los adjuntos (`use-pursuit-adjuntos.ts`): cuerpo
 * crudo con el nombre en cabecera, y enlace firmado. El título también va en
 * cabecera: el de un currículum nombra a una persona y una URL acaba en logs.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { organizacionResuelta, useActiveOrganizationId, type OrganizacionActiva } from "@/hooks/use-organization";
import { refrescarAdjuntos } from "@/hooks/use-pursuit-adjuntos";
import { nombreParaCabecera, type Adjunto } from "@/lib/adjuntos";
import { apiMutate, fetchBlobWithAuth, fetchWithAuth } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import type { DocumentoBiblioteca } from "@/lib/biblioteca";
import { guardarFichero } from "@/lib/export";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { bibliotecaKeys } from "@/lib/query-keys";
import { conOrganizacion } from "@/lib/utils";

export type DatosDocumento = Schemas["DocumentoBibliotecaIn"];

function ruta(organizationId: OrganizacionActiva, documentoId?: number): string {
  const base = `/api/v1/organizations/${organizationId}/documentos`;
  return documentoId == null ? base : `${base}/${documentoId}`;
}

/** Toda la biblioteca: el tope del servidor la mantiene en una sola lista. */
export function useBiblioteca(organizationId: OrganizacionActiva) {
  return useQuery({
    queryKey: bibliotecaKeys.lista(organizationId),
    queryFn: ({ signal }) => fetchWithAuth<DocumentoBiblioteca[]>(ruta(organizationId), { signal }),
    enabled: organizationId != null,
    staleTime: 30_000,
    meta: META_ERROR_EN_LINEA,
  });
}

function useRefrescar() {
  const queryClient = useQueryClient();
  return () => queryClient.invalidateQueries({ queryKey: bibliotecaKeys.all });
}

export function useSubirDocumento(organizationId: number) {
  return useMutation({
    meta: { errorTitle: "No se pudo subir el documento" },
    mutationFn: ({ fichero, contentType, datos }: { fichero: File; contentType: string; datos: DatosDocumento }) => {
      const query = new URLSearchParams({ tipo: datos.tipo });
      if (datos.vigente_hasta) query.set("vigente_hasta", datos.vigente_hasta);
      return fetchWithAuth<DocumentoBiblioteca>(`${ruta(organizationId)}?${query}`, {
        method: "POST",
        body: fichero,
        headers: {
          "Content-Type": contentType,
          "X-Filename": nombreParaCabecera(fichero.name),
          "X-Titulo": nombreParaCabecera(datos.titulo),
        },
      });
    },
    onSuccess: useRefrescar(),
  });
}

export function useCorregirDocumento(organizationId: number) {
  return useMutation({
    meta: { errorTitle: "No se pudo guardar el documento" },
    mutationFn: ({ documentoId, datos }: { documentoId: number; datos: DatosDocumento }) =>
      apiMutate<DocumentoBiblioteca>("PATCH", ruta(organizationId, documentoId), datos),
    onSuccess: useRefrescar(),
  });
}

/** Borra el fichero y su ficha. Las copias ya adjuntadas a una oferta se quedan. */
export function useBorrarDocumento(organizationId: number) {
  return useMutation({
    meta: { errorTitle: "No se pudo borrar el documento" },
    mutationFn: (documentoId: number) => apiMutate<void>("DELETE", ruta(organizationId, documentoId)),
    onSuccess: useRefrescar(),
  });
}

export function useDescargarDocumento(organizationId: number) {
  return useMutation({
    meta: { errorTitle: "No se pudo descargar el documento" },
    mutationFn: async (documento: Pick<DocumentoBiblioteca, "id" | "filename">) => {
      const enlace = await fetchWithAuth<Schemas["PursuitAttachmentLink"]>(
        `${ruta(organizationId, documento.id)}/enlace`,
      );
      guardarFichero(documento.filename, await fetchBlobWithAuth(enlace.path));
    },
  });
}

/** Copia un documento como adjunto de la oportunidad, sin bajarlo al navegador. */
export function useAdjuntarDeBiblioteca(pursuitId: number) {
  const queryClient = useQueryClient();
  const organizationId = useActiveOrganizationId();
  return useMutation({
    meta: { errorTitle: "No se pudo añadir el documento" },
    mutationFn: (documentoId: number) => {
      if (!organizacionResuelta(organizationId)) throw new Error("Aún no se sabe en qué organización estás.");
      return apiMutate<Adjunto>(
        "POST",
        conOrganizacion(`/api/v1/pursuits/${pursuitId}/adjuntos/desde-biblioteca`, organizationId),
        { documento_id: documentoId },
      );
    },
    onSuccess: () => refrescarAdjuntos(queryClient, pursuitId, organizationId),
  });
}
