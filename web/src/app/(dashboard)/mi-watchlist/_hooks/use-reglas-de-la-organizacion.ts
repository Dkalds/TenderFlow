"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiMutate, fetchWithAuth } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { watchlistKeys } from "@/lib/query-keys";
import { conOrganizacion } from "@/lib/utils";
import { organizacionResuelta, useActiveOrganizationId, useOrganizations } from "@/hooks/use-organization";
import type { ApiRule, RuleBody } from "./watchlist-rule-types";

/** Raíz de los endpoints de reglas (sesión por cookie, como el resto del dash). */
export const RULES_KEY = "/api/v1/watchlist/rules";

/** `sugeridas` son reglas sin guardar: aún no tienen id. */
export type ReglasDeLaOrganizacion = { items?: ApiRule[]; sugeridas?: ApiRule[] };
const SIN_REGLAS: ApiRule[] = [];

export function useEquipoRegla(ruleId: number, organizationId: number) {
  const qc = useQueryClient();
  const org = useOrganizations().data?.find((o) => o.id === organizationId);
  const actualizar = useMutation({
    meta: { errorTitle: "No se pudo actualizar la alerta de equipo" },
    mutationFn: (cambio: Omit<Schemas["ParticipacionRegla"], "organization_id">) =>
      apiMutate("PUT", `${RULES_KEY}/${ruleId}/equipo`, { ...cambio, organization_id: organizationId }),
    onSettled: () => qc.invalidateQueries({ queryKey: watchlistKeys.reglasDe(organizationId) }),
  });
  return { actualizar, puedeEscribir: !!org && org.role !== "viewer" && !org.is_personal };
}

/**
 * Las reglas de Mi Watchlist son las de la organización activa, la misma
 * cuyos avisos enseña la campana (CU-04, CU-29).
 *
 * Sin `organization_id` el backend resolvía la personal: quien tenía un equipo
 * activo creaba aquí reglas cuyas alertas iban a la campana de su organización
 * personal y no le llegaban nunca. Leer, crear, editar y borrar pasan por la
 * organización que devuelve este hook.
 */
export function useReglasDeLaOrganizacion() {
  const organizationId = useActiveOrganizationId();
  // En caché, la respuesta entera: el onboarding lee la misma clave.
  const reglas = useQuery<ReglasDeLaOrganizacion>({
    queryKey: watchlistKeys.reglasDe(organizationId),
    queryFn: () => fetchWithAuth(conOrganizacion(RULES_KEY, organizationId)),
    enabled: organizacionResuelta(organizationId),
    // La pantalla pinta el fallo en línea (`PanelError`): sin toast encima.
    meta: META_ERROR_EN_LINEA,
  });
  return {
    organizationId,
    reglas,
    /** Sin definir mientras no se sabe cuáles hay. */
    items: reglas.data && (reglas.data.items ?? SIN_REGLAS),
    /** Lo que el ámbito de la organización pide vigilar y ninguna regla cubre. */
    sugeridas: reglas.data?.sugeridas ?? SIN_REGLAS,
    /** El cuerpo de un alta o una edición, en la organización activa. */
    enLaOrganizacion: (body: RuleBody) => ({ ...body, organization_id: organizationId ?? undefined }),
  };
}
