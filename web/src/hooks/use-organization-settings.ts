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
import { organizationKeys, pursuitKeys, radarKeys } from "@/lib/query-keys";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";

/** Alias histórico; la fábrica canónica es `organizationKeys` de `lib/query-keys`. */
const organizationSettingsKeys = {
  detail: organizationKeys.settings,
};

export function useOrganizationSettings(organizationId: OrganizacionActiva) {
  return useQuery({
    queryKey: organizationSettingsKeys.detail(organizationId),
    queryFn: () =>
      fetchWithAuth<OrganizationSettingsOut>(`/api/v1/organizations/${organizationId}/settings`),
    enabled: organizationId != null,
    staleTime: 60_000,
    meta: META_ERROR_EN_LINEA,
  });
}

/**
 * El cuerpo del PUT: la configuración guardada con el cambio encima.
 *
 * El backend **escribe el cuerpo entero** (`services/organizations.py::
 * update_settings`: «se escribe el cuerpo entero, no sólo `tecnologias`»), y
 * el DTO declara el ámbito de mercado (F6.1) y las probabilidades por etapa
 * (F4.1). Mandar sólo la clave que se edita devolvía 200 y dejaba el resto a
 * sus valores vacíos: guardar las tecnologías borraba en silencio las
 * probabilidades, y al revés. Aquí se parte de lo guardado y se quitan las
 * claves de solo lectura de la respuesta (`extra="forbid"` las rechazaría).
 *
 * `datos_licitador` solo viaja si es lo que se cambia: el backend no la toca
 * cuando falta, y reenviarla desde la caché desharía lo que otro guardó.
 */
export function cuerpoDeAjustes(
  guardados: OrganizationSettingsOut,
  cambio: Partial<OrganizationSettings>,
): OrganizationSettings {
  const {
    organization_id: _organizacion,
    tecnologias_disponibles: _disponibles,
    probabilidades_etapa_default: _defaults,
    datos_licitador: _licitador,
    ...ajustes
  } = guardados;
  return { ...ajustes, ...cambio };
}

export function useUpdateOrganizationSettings(organizationId: OrganizacionActiva) {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { errorTitle: "No se pudo guardar la configuración de la organización" },
    /**
     * `cambio` puede ser una función de lo guardado, para la clave que se
     * completa en vez de sustituirse entera (una probabilidad de cinco).
     */
    mutationFn: async (
      cambio:
        | Partial<OrganizationSettings>
        | ((guardados: OrganizationSettingsOut) => Partial<OrganizationSettings>),
    ) => {
      const url = `/api/v1/organizations/${organizationId}/settings`;
      // Lo guardado sale de la caché de la pantalla; si no está (nadie la ha
      // pintado), se pide: sin ello el PUT borraría lo que no se ve.
      const guardados =
        queryClient.getQueryData<OrganizationSettingsOut>(
          organizationSettingsKeys.detail(organizationId),
        ) ?? (await fetchWithAuth<OrganizationSettingsOut>(url));
      return apiMutate<OrganizationSettingsOut>("PUT", url, cuerpoDeAjustes(guardados, typeof cambio === "function" ? cambio(guardados) : cambio));
    },
    onSuccess: (settings) => {
      queryClient.setQueryData(organizationSettingsKeys.detail(organizationId), settings);
      // El Radar acota su universo con estas familias y el valor ponderado del
      // pipeline usa las probabilidades por etapa: las dos cachés dejan de ser
      // válidas aquí y no en el siguiente refetch por tiempo.
      return Promise.all([
        queryClient.invalidateQueries({ queryKey: organizationKeys.all }),
        queryClient.invalidateQueries({ queryKey: radarKeys.scoring }),
        queryClient.invalidateQueries({ queryKey: pursuitKeys.metrics }),
        // El objetivo anual y las probabilidades se leen en Dirección.
        queryClient.invalidateQueries({ queryKey: pursuitKeys.direccionTodos }),
      ]);
    },
  });
}
