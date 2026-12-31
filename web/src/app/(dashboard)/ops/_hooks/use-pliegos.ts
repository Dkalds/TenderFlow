"use client";

/** Pliegos de lo que está en plazo (`/admin/pliegos`) y pedir que se lea uno ya. */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiGet, apiMutate } from "@/lib/api-client";
import type { FactSheetExtractionState, Schemas } from "@/lib/api-types";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { adminKeys, fichaKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";

export type PliegosResumen = Schemas["PliegosResumen"];

export function usePliegos() {
  return useQuery({
    queryKey: adminKeys.pliegos,
    queryFn: () => apiGet("/api/v1/admin/pliegos"),
    // La API la guarda diez minutos: volver a la pestaña no trae nada nuevo antes.
    staleTime: 10 * 60_000,
    meta: META_ERROR_EN_LINEA,
  });
}

/** La misma lectura que lanza la ficha: gasta del cupo de IA de quien la pide. */
export function useLeerPliego() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: string) =>
      apiMutate<FactSheetExtractionState>(
        "POST",
        `/api/v1/licitaciones/${encodeURIComponent(id)}/ficha-pliego/extract-async`,
      ),
    onSuccess: (estado, id) => {
      toast.success("Pliego en cola: la ficha estará en unos minutos.");
      queryClient.setQueryData(fichaKeys.estado(id), estado);
    },
    meta: { errorTitle: "No se pudo mandar a leer el pliego" },
  });
}
