"use client";

/**
 * Importar el histórico de ofertas (CU-59): `POST /pursuits/historico/lectura` lee la
 * hoja y `POST /pursuits/historico` dice qué pasaría con cada fila o, con `confirmar`,
 * la importa. El fichero viaja como cuerpo crudo, igual que los adjuntos.
 */

import * as React from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useActiveOrganizationId } from "@/hooks/use-organization";
import { invalidatePursuits } from "@/hooks/use-pursuits";
import { apiMutate, fetchWithAuth } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { radarKeys } from "@/lib/query-keys";
import { conOrganizacion } from "@/lib/utils";

export function useLeerHistorico() {
  const organizationId = useActiveOrganizationId();
  return useMutation({
    meta: META_ERROR_EN_LINEA,
    mutationFn: (fichero: File) =>
      fetchWithAuth<Schemas["HojaHistorico"]>(conOrganizacion("/api/v1/pursuits/historico/lectura", organizationId), {
        method: "POST",
        body: fichero,
        headers: { "Content-Type": "application/octet-stream" },
      }),
  });
}

export function useRevisarHistorico() {
  const organizationId = useActiveOrganizationId();
  return useMutation({
    meta: META_ERROR_EN_LINEA,
    mutationFn: (body: Omit<Schemas["HistoricoIn"], "organization_id">) =>
      apiMutate<Schemas["RevisionHistorico"]>("POST", "/api/v1/pursuits/historico", {
        ...body,
        organization_id: organizationId ?? null,
      }),
  });
}

/**
 * Relee lo que depende de las oportunidades cuando se va quien la usa, y no al importar:
 * el botón vive en los estados vacíos, que desaparecen con los datos nuevos y se
 * llevarían el diálogo antes de que nadie lea qué se ha importado.
 */
export function useRefrescarAlCerrar(importado: boolean) {
  const queryClient = useQueryClient();
  React.useEffect(() => {
    if (!importado) return;
    return () => {
      void invalidatePursuits(queryClient);
      void queryClient.invalidateQueries({ queryKey: radarKeys.scoring });
    };
  }, [importado, queryClient]);
}
