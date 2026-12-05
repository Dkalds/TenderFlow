"use client";

import { useQuery } from "@tanstack/react-query";
import { fetchWithAuth } from "@/lib/api-client";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { watchlistKeys } from "@/lib/query-keys";
import { conOrganizacion } from "@/lib/utils";
import { organizacionResuelta, useActiveOrganizationId } from "@/hooks/use-organization";
import type { ApiRule, RuleBody } from "./watchlist-rule-types";

/** Raíz de los endpoints de reglas (sesión por cookie, como el resto del dash). */
export const RULES_KEY = "/api/v1/watchlist/rules";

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
  const reglas = useQuery<ApiRule[]>({
    queryKey: watchlistKeys.reglasDe(organizationId),
    queryFn: async () => {
      const data = await fetchWithAuth<{ items?: ApiRule[] }>(conOrganizacion(RULES_KEY, organizationId));
      return data.items ?? [];
    },
    enabled: organizacionResuelta(organizationId),
    // La lista pinta el fallo en línea (`PanelError`): sin toast encima.
    meta: META_ERROR_EN_LINEA,
  });
  return {
    organizationId,
    reglas,
    /** El cuerpo de un alta o una edición, en la organización activa. */
    enLaOrganizacion: (body: RuleBody) => ({ ...body, organization_id: organizationId ?? undefined }),
  };
}
