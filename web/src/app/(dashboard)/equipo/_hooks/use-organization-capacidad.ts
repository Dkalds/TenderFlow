"use client";

/**
 * Identidad fiscal y perfil de capacidad de la organización (S2.1 y S2.2).
 *
 * Vive aquí y no en `hooks/use-organization.ts` porque solo lo consume la
 * pestaña «Empresa» de `/equipo`, igual que `use-invitations.ts`. Los
 * tipos salen del cliente generado (`Schemas[...]`): la forma la define el
 * backend, no este fichero.
 *
 * Los NIFs solo los sirve la API a owner/admin, así que su query se pide
 * `enabled` solo cuando quien mira puede gestionarlos: pedirla como `member`
 * daría un 403 en cada carga, ruido sin ninguna información nueva. El perfil
 * de capacidad sí lo lee cualquier miembro, `viewer` incluido — es lo que
 * explica por qué el checklist de una oportunidad dice «desconocido».
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiMutate, fetchWithAuth } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { bibliotecaKeys, organizationKeys, radarKeys } from "@/lib/query-keys";

export type OrganizationNifs = Schemas["OrganizationNifsOut"];
export type OrganizationNifIn = Schemas["OrganizationNif"];
export type OrganizationCapabilities = Schemas["OrganizationCapabilitiesOut"];
export type OrganizationCapabilitiesIn = Schemas["OrganizationCapabilities"];

/**
 * Las claves viven en `organizationKeys`: los primeros pasos del Resumen leen
 * los mismos dos recursos y tienen que compartir su entrada de caché.
 */
const capacidadKeys = {
  nifs: organizationKeys.nifs,
  capabilities: organizationKeys.capabilities,
};

export function useOrganizationNifs(organizationId: number | null, enabled: boolean) {
  return useQuery({
    queryKey: capacidadKeys.nifs(organizationId),
    queryFn: () => fetchWithAuth<OrganizationNifs>(`/api/v1/organizations/${organizationId}/nifs`),
    enabled: organizationId != null && enabled,
    staleTime: 30_000,
    // Las dos tarjetas pintan su fallo en línea: sin toast encima.
    meta: META_ERROR_EN_LINEA,
  });
}

export function useSaveOrganizationNifs(organizationId: number | null) {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { errorTitle: "No se pudo guardar la identidad fiscal" },
    mutationFn: (nifs: OrganizationNifIn[]) =>
      apiMutate<OrganizationNifs>("PUT", `/api/v1/organizations/${organizationId}/nifs`, {
        nifs,
      }),
    onSuccess: (data) => {
      // Se siembra la caché con la respuesta en vez de invalidar: el PUT
      // devuelve exactamente lo que quedó guardado (NIFs ya normalizados y
      // resueltos contra el maestro), así que una recarga solo repetiría la
      // misma respuesta y haría parpadear la tabla.
      queryClient.setQueryData(capacidadKeys.nifs(organizationId), data);
      // De los NIF salen las referencias que se proponen y qué documentos se rellenan solos.
      void queryClient.invalidateQueries({ queryKey: capacidadKeys.capabilities(organizationId) });
      // Y cuál de las empresas que ganan es la tuya.
      void queryClient.invalidateQueries({ queryKey: organizationKeys.settings(organizationId) });
      // Con los NIF y la facturación se decide qué licitaciones no se pueden ganar.
      void queryClient.invalidateQueries({ queryKey: radarKeys.scoring });
      void queryClient.invalidateQueries({ queryKey: organizationKeys.alcance(organizationId) });
    },
  });
}

export function useOrganizationCapabilities(organizationId: number | null) {
  return useQuery({
    queryKey: capacidadKeys.capabilities(organizationId),
    queryFn: () => fetchWithAuth<OrganizationCapabilities>(`/api/v1/organizations/${organizationId}/capabilities`),
    enabled: organizationId != null,
    staleTime: 30_000,
    meta: META_ERROR_EN_LINEA,
  });
}

export function useSaveOrganizationCapabilities(organizationId: number | null) {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { errorTitle: "No se pudo guardar lo que acredita la empresa" },
    /**
     * El `PUT` reemplaza el perfil entero, y aquí se edita por partes: el resto se
     * lee en el momento, no de la caché, para no pisar lo que guardó otra persona.
     */
    mutationFn: async (cambio: (guardado: OrganizationCapabilitiesIn) => Partial<OrganizationCapabilitiesIn>) => {
      const url = `/api/v1/organizations/${organizationId}/capabilities`;
      const { certificaciones, facturacion, referencias, perfiles_equipo } =
        await fetchWithAuth<OrganizationCapabilities>(url);
      const guardado = {
        certificaciones: certificaciones ?? [],
        facturacion: facturacion ?? [],
        referencias: referencias ?? [],
        perfiles_equipo: perfiles_equipo ?? [],
      };
      return apiMutate<OrganizationCapabilities>("PUT", url, { ...guardado, ...cambio(guardado) });
    },
    onSuccess: (data) => {
      queryClient.setQueryData(capacidadKeys.capabilities(organizationId), data);
      // La biblioteca enlaza sus certificados por el nombre que hay aquí.
      void queryClient.invalidateQueries({ queryKey: bibliotecaKeys.lista(organizationId) });
      void queryClient.invalidateQueries({ queryKey: radarKeys.scoring });
      return queryClient.invalidateQueries({ queryKey: organizationKeys.alcance(organizationId) });
    },
  });
}

/** A cuántos concursos abiertos llega la empresa y qué le abriría más. */
export function useAlcance(organizationId: number | null) {
  return useQuery({
    queryKey: organizationKeys.alcance(organizationId),
    queryFn: ({ signal }) =>
      fetchWithAuth<Schemas["AlcanceEmpresa"]>(`/api/v1/organizations/${organizationId}/alcance`, { signal }),
    enabled: organizationId != null,
    staleTime: 5 * 60_000,
    meta: META_ERROR_EN_LINEA,
  });
}

/** Qué es un certificado y hasta cuándo vale, leído de su PDF. No lo guarda. */
export function useLeerCertificado(organizationId: number) {
  return useMutation({
    // Si no se puede leer, se escribe a mano: lo dice la propia pantalla.
    meta: META_ERROR_EN_LINEA,
    mutationFn: (fichero: File) =>
      fetchWithAuth<Schemas["LecturaCertificado"]>(`/api/v1/organizations/${organizationId}/documentos/lectura`, {
        method: "POST",
        body: fichero,
        headers: { "Content-Type": "application/pdf" },
      }),
  });
}
