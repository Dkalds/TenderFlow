"use client";

import { useQuery } from "@tanstack/react-query";
import { useDebounce } from "@/hooks/use-debounce";
import { ApiError, apiGet } from "@/lib/api-client";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { perfilKeys } from "@/lib/query-keys";

/** Empresas del maestro por nombre o NIF, para que elijas la tuya. */
export function useEmpresas(texto: string) {
  const q = useDebounce(texto.trim(), 250);
  const consulta = useQuery({
    queryKey: perfilKeys.empresas(q),
    queryFn: () => apiGet("/api/v1/empresas", { params: { query: { q, limit: 5 } } }),
    enabled: q.length > 1,
    staleTime: 60_000,
    meta: META_ERROR_EN_LINEA,
  });
  return { ...consulta, buscado: q };
}

/** El perfil que sale de los contratos públicos de esa empresa. */
export function usePropuesta(empresaId: number | null) {
  return useQuery({
    queryKey: perfilKeys.propuesta(empresaId ?? 0),
    queryFn: () => apiGet("/api/v1/me/profile/propuesta", { params: { query: { empresa_id: empresaId ?? 0 } } }),
    enabled: empresaId !== null,
    staleTime: Infinity,
    retry: false,
    meta: META_ERROR_EN_LINEA,
  });
}

/** El de la empresa con ese NIF. Que no la conozcamos es una respuesta, `null`, y no un fallo. */
export function usePropuestaPorNif(nif: string | null) {
  return useQuery({
    queryKey: perfilKeys.propuestaPorNif(nif ?? ""),
    queryFn: async () => {
      try {
        return await apiGet("/api/v1/me/profile/propuesta", { params: { query: { nif: nif ?? "" } } });
      } catch (error) {
        if (error instanceof ApiError && error.status === 404) return null;
        throw error;
      }
    },
    enabled: nif !== null,
    staleTime: Infinity,
    retry: false,
    meta: META_ERROR_EN_LINEA,
  });
}
