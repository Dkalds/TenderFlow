"use client";

/**
 * Documentos del kit prerrellenados (`GET /pursuits/{id}/kit/documentos/…`, CU-46).
 *
 * Qué falta y qué modelo trae el pliego lo dice la API, que compone el mismo
 * documento que se descarga: con el mismo tipo de IVA, la lista y el fichero no
 * pueden discrepar.
 */
import { keepPreviousData, useMutation, useQuery } from "@tanstack/react-query";
import { fetchBlobWithAuth, fetchWithAuth } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { organizacionResuelta, useActiveOrganizationId } from "@/hooks/use-organization";
import { descargarBlob } from "@/lib/export";
import { pursuitKeys } from "@/lib/query-keys";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { conOrganizacion } from "@/lib/utils";

export type DocumentoKit = Schemas["DocumentoKit"];
export type HuecoDocumento = Schemas["HuecoDocumento"];
export type TipoPlantilla = DocumentoKit["plantilla"];

const ruta = (pursuitId: number, plantilla: string) => `/api/v1/pursuits/${pursuitId}/kit/documentos/${plantilla}`;
const conIva = (ivaPct: number | null) => (ivaPct == null ? undefined : { iva_pct: String(ivaPct) });

export function useDocumentoKit(pursuitId: number, plantilla: TipoPlantilla, ivaPct: number | null) {
  const organizationId = useActiveOrganizationId();
  return useQuery({
    queryKey: [...pursuitKeys.documentosKit(pursuitId), plantilla, organizationId, ivaPct],
    queryFn: ({ signal }) =>
      fetchWithAuth<DocumentoKit>(conOrganizacion(ruta(pursuitId, plantilla), organizationId, conIva(ivaPct)), {
        signal,
      }),
    enabled: organizacionResuelta(organizationId),
    // Lo que falta se arregla en otras pantallas: al volver se pregunta otra vez.
    staleTime: 0,
    placeholderData: keepPreviousData,
    meta: META_ERROR_EN_LINEA,
  });
}

export function useDescargarDocumentoKit(pursuitId: number, plantilla: TipoPlantilla) {
  const organizationId = useActiveOrganizationId();
  return useMutation({
    meta: { errorTitle: "No se pudo descargar el documento" },
    mutationFn: async (ivaPct: number | null) => {
      const blob = await fetchBlobWithAuth(
        conOrganizacion(ruta(pursuitId, `${plantilla}.docx`), organizationId, conIva(ivaPct)),
      );
      descargarBlob(`${plantilla.replaceAll("_", "-")}-oportunidad-${pursuitId}.docx`, blob, "documento-kit");
    },
  });
}
