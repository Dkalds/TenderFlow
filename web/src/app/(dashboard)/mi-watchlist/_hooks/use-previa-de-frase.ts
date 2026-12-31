"use client";

import { queryOptions, useQuery, useQueryClient } from "@tanstack/react-query";
import { useDebounce } from "@/hooks/use-debounce";
import { organizacionResuelta, type OrganizacionActiva, useActiveOrganizationId } from "@/hooks/use-organization";
import { apiMutate } from "@/lib/api-client";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { watchlistKeys } from "@/lib/query-keys";
import { PREVIEW_URL, type PreviewRegla } from "./use-preview-regla";

/** Es un POST que no escribe nada: se cachea por frase, como una lectura. */
const previaDe = (organizationId: OrganizacionActiva, frase: string) =>
  queryOptions({
    queryKey: watchlistKeys.previaDeFrase(organizationId, frase),
    queryFn: () =>
      apiMutate<PreviewRegla>("POST", PREVIEW_URL, { frase, organization_id: organizationId ?? undefined }),
    staleTime: 60_000,
    // Una frase que se contradice falla siempre igual: lo que hay que hacer es cambiarla.
    retry: false,
    meta: META_ERROR_EN_LINEA,
  });

/** Lo que se entiende de lo escrito y lo que traería hoy, mientras se escribe. */
export function usePreviaDeFrase(escrito: string) {
  const qc = useQueryClient();
  const organizationId = useActiveOrganizationId();
  const frase = escrito.trim();
  const asentada = useDebounce(frase, 400);
  const consulta = useQuery({
    ...previaDe(organizationId, asentada),
    enabled: asentada !== "" && organizacionResuelta(organizationId),
    // Entre una pausa y la siguiente se queda lo anterior: vaciarlo parpadeaba.
    placeholderData: (previa) => previa,
  });
  return {
    previa: frase ? consulta.data : undefined,
    error: frase === asentada ? consulta.error : null,
    mirando: frase !== "" && (frase !== asentada || consulta.isFetching),
    /** La previa de lo que hay escrito ahora mismo, sin esperar a la pausa: Enter no la espera. */
    leer: () => qc.fetchQuery(previaDe(organizationId, frase)),
  };
}
