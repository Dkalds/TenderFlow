"use client";

/**
 * Lo que el healthcheck deja guardado: sus avisos y el tamaño de la base.
 *
 * Las dos rutas son de administrador: quien monta la tarjeta decide, y así la
 * consulta ni sale para quien iba a recibir un 403.
 */

import { useQuery } from "@tanstack/react-query";
import { apiGet } from "@/lib/api-client";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { adminKeys } from "@/lib/query-keys";

export function useAvisos() {
  return useQuery({
    queryKey: adminKeys.avisos,
    queryFn: () => apiGet("/api/v1/admin/avisos"),
    staleTime: 60_000,
    // La pantalla se deja abierta: un chequeo nuevo aparece sin recargarla.
    refetchInterval: 5 * 60_000,
    meta: META_ERROR_EN_LINEA,
  });
}

export function useBaseDatos() {
  return useQuery({
    queryKey: adminKeys.baseDatos,
    queryFn: () => apiGet("/api/v1/admin/base-datos"),
    staleTime: 5 * 60_000,
    meta: META_ERROR_EN_LINEA,
  });
}
