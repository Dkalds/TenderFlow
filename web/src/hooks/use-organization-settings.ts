"use client";

/**
 * Configuración de producto de la organización: qué familias tecnológicas
 * vende el equipo.
 *
 * El diccionario de familias (SAP, MICROSOFT, ORACLE…) vive en el backend y no
 * se copia aquí: `tecnologias_disponibles` viaja en la respuesta justo para
 * que el selector no mantenga una lista paralela que se desincronice cuando se
 * añada una familia nueva.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiMutate, fetchWithAuth } from "@/lib/api-client";
import type { OrganizationSettings, OrganizationSettingsOut } from "@/lib/api-types";
import { type OrganizacionActiva } from "@/hooks/use-organization";
import { organizationKeys, perfilKeys, pursuitKeys, radarKeys } from "@/lib/query-keys";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";

/** Alias histórico; la fábrica canónica es `organizationKeys` de `lib/query-keys`. */
const organizationSettingsKeys = {
  detail: organizationKeys.settings,
};

export function useOrganizationSettings(organizationId: OrganizacionActiva) {
  return useQuery({
    queryKey: organizationSettingsKeys.detail(organizationId),
    queryFn: () => fetchWithAuth<OrganizationSettingsOut>(`/api/v1/organizations/${organizationId}/settings`),
    enabled: organizationId != null,
    staleTime: 60_000,
    meta: META_ERROR_EN_LINEA,
  });
}

/**
 * Guarda solo la clave que cambia: el backend deja las demás como están
 * (`services/organizations.py::update_settings`). Reenviar la configuración
 * entera desde la caché borraba lo que otro administrador hubiera guardado
 * mientras tanto.
 *
 * `objetivoAnio`: de qué año es el objetivo que se guarda. Sin él, del que corre.
 */
export function useUpdateOrganizationSettings(organizationId: OrganizacionActiva, objetivoAnio?: number) {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { errorTitle: "No se pudo guardar la configuración de la organización" },
    /**
     * `cambio` puede ser una función de lo guardado, para la clave que se
     * completa en vez de sustituirse entera (una probabilidad de cinco). Lo
     * guardado se pide en el momento, no sale de la caché.
     */
    mutationFn: async (
      cambio: Partial<OrganizationSettings> | ((guardados: OrganizationSettingsOut) => Partial<OrganizationSettings>),
    ) => {
      const url = `/api/v1/organizations/${organizationId}/settings`;
      const cuerpo = typeof cambio === "function" ? cambio(await fetchWithAuth<OrganizationSettingsOut>(url)) : cambio;
      return apiMutate<OrganizationSettingsOut>(
        "PUT",
        objetivoAnio ? `${url}?objetivo_anio=${objetivoAnio}` : url,
        cuerpo,
      );
    },
    onSuccess: (settings) => {
      queryClient.setQueryData(organizationSettingsKeys.detail(organizationId), settings);
      // El Radar y la vista previa de Mi perfil acotan su universo con este ámbito
      // y el valor ponderado del pipeline usa las probabilidades por etapa: esas
      // cachés dejan de ser válidas aquí y no en el siguiente refetch por tiempo.
      return Promise.all([
        queryClient.invalidateQueries({ queryKey: organizationKeys.all }),
        queryClient.invalidateQueries({ queryKey: radarKeys.scoring }),
        queryClient.invalidateQueries({ queryKey: perfilKeys.calculado }),
        queryClient.invalidateQueries({ queryKey: pursuitKeys.metrics }),
        // El objetivo anual y las probabilidades se leen en Dirección.
        queryClient.invalidateQueries({ queryKey: pursuitKeys.direccionTodos }),
      ]);
    },
  });
}
