"use client";

/** Qué ha pasado con un expediente concreto (`/admin/expedientes/{id}`). */

import { useQuery } from "@tanstack/react-query";
import { fetchWithAuth } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { adminKeys } from "@/lib/query-keys";

export type Diagnostico = Schemas["DiagnosticoExpediente"];

/** Sin `id` no pide nada: es una búsqueda, no una lista. */
export function useDiagnosticoExpediente(id: string) {
  return useQuery({
    queryKey: adminKeys.expediente(id),
    queryFn: () => fetchWithAuth<Diagnostico>(`/api/v1/admin/expedientes/${encodeURIComponent(id)}`),
    enabled: id !== "",
    // El fallo (y el «no existe») se dice bajo el buscador: sin toast encima.
    meta: META_ERROR_EN_LINEA,
  });
}

/**
 * El identificador que hay en lo pegado: el propio identificador, el `?lic=` o
 * `?ver=` de un enlace de la app, o la referencia con la que acaba el de una ficha
 * pública, que la API sabe leer.
 */
export function idDeLoPegado(texto: string): string {
  const pegado = texto.trim();
  // Un `placsp:123:EXP` también es una URL válida para `new URL`.
  if (!/^https?:\/\//i.test(pegado) || !URL.canParse(pegado)) return pegado;
  const { searchParams, pathname } = new URL(pegado);
  return searchParams.get("lic") ?? searchParams.get("ver") ?? pathname.split("/").filter(Boolean).at(-1) ?? pegado;
}
