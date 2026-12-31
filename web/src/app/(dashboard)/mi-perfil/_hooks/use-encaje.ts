"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useDebounce } from "@/hooks/use-debounce";
import { useActiveOrganizationId } from "@/hooks/use-organization";
import { apiGet, apiMutate, fetchWithAuth } from "@/lib/api-client";
import type { LicitacionSummary } from "@/lib/api-types";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { licitacionesKeys, perfilKeys, watchlistKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import type { Encaje } from "../_lib/textos";

/** Por qué una licitación es para ti, o no, con el perfil que hay en pantalla. */
export function useEncaje(cuerpo: string | null, licitacionId: string | null) {
  return useQuery({
    queryKey: perfilKeys.encaje(cuerpo ?? "", licitacionId),
    queryFn: ({ signal }) =>
      fetchWithAuth<Encaje>(`/api/v1/me/profile/encaje?licitacion_id=${encodeURIComponent(licitacionId ?? "")}`, {
        method: "POST",
        body: cuerpo,
        signal,
      }),
    enabled: cuerpo !== null && licitacionId !== null,
    // Al cambiar el perfil se sigue viendo lo de antes, pero solo de la misma licitación.
    placeholderData: (previa) => (previa?.id_externo === licitacionId ? previa : undefined),
    staleTime: 60_000,
    retry: false,
    meta: META_ERROR_EN_LINEA,
  });
}

const RESULTADOS = 5;

/** Las abiertas que llevan ese texto en el órgano o en el título: el listado los busca por separado. */
export function useBusquedaDeAbiertas(texto: string) {
  const q = useDebounce(texto.trim(), 250);
  const consulta = useQuery({
    queryKey: licitacionesKeys.list({ perfil: q }),
    queryFn: async (): Promise<LicitacionSummary[]> => {
      const pedir = (filtro: { organo: string } | { q: string }) =>
        apiGet("/api/v1/licitaciones", { params: { query: { ...filtro, solo_abiertas: true, limit: RESULTADOS } } });
      const [porOrgano, porTexto] = await Promise.all([pedir({ organo: q }), pedir({ q })]);
      const todas = new Map([...porOrgano.items, ...porTexto.items].map((l) => [l.id_externo, l]));
      return [...todas.values()].slice(0, RESULTADOS);
    },
    enabled: q.length > 1,
    staleTime: 60_000,
    meta: META_ERROR_EN_LINEA,
  });
  return { ...consulta, buscado: q };
}

/** «Avisarme»: una alerta con esa palabra, como las de Mi Watchlist. */
export function useAvisarme() {
  const queryClient = useQueryClient();
  const organizationId = useActiveOrganizationId();
  // El chequeo tarda en enterarse de que ya la tiene: un segundo clic crearía otra igual.
  const [avisadas, setAvisadas] = useState<readonly string[]>([]);
  const { mutate } = useMutation({
    mutationFn: (palabra: string) =>
      apiMutate("POST", "/api/v1/watchlist/rules", {
        nombre: palabra,
        keyword: palabra,
        organization_id: organizationId ?? undefined,
      }),
    onMutate: (palabra) => setAvisadas((otras) => [...otras, palabra]),
    onSuccess: (_, palabra) => {
      void queryClient.invalidateQueries({ queryKey: perfilKeys.calculado });
      void queryClient.invalidateQueries({ queryKey: watchlistKeys.rules });
      toast.success(`Te avisaremos cuando salga una con «${palabra}».`);
    },
    onError: (_, palabra) => setAvisadas((otras) => otras.filter((otra) => otra !== palabra)),
    meta: { errorTitle: "No se pudo crear la alerta" },
  });
  return { avisadas, avisarme: mutate };
}
