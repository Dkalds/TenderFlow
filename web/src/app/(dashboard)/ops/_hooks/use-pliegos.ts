"use client";

/** Pliegos de lo que está en plazo (`/admin/pliegos`) y pedir que se lea uno ya. */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiGet, apiMutate } from "@/lib/api-client";
import type { FactSheetExtractionState, Schemas } from "@/lib/api-types";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { adminKeys, fichaKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";

/** `en_cola`: lo pedido desde aquí. La API no lo dice, porque guarda la misma lista diez minutos. */
export type PliegosResumen = Schemas["PliegosResumen"] & { en_cola?: readonly string[] };

export function usePliegos() {
  return useQuery({
    queryKey: adminKeys.pliegos,
    queryFn: (): Promise<PliegosResumen> => apiGet("/api/v1/admin/pliegos"),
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
      queryClient.setQueryData<PliegosResumen>(
        adminKeys.pliegos,
        (antes) => antes && { ...antes, en_cola: [...(antes.en_cola ?? []), id] },
      );
    },
    meta: { errorTitle: "No se pudo mandar a leer el pliego" },
  });
}
