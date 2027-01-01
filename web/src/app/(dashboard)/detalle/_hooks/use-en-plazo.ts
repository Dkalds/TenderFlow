"use client";

import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { organizacionResuelta, useActiveOrganizationId } from "@/hooks/use-organization";
import { fetchWithAuth } from "@/lib/api-client";
import type { LicitacionesCursorPage, Schemas } from "@/lib/api-types";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { radarKeys } from "@/lib/query-keys";
import { conOrganizacion, diaISO } from "@/lib/utils";
import { aFila, type Fila } from "../_lib/en-plazo/filtros";

export interface EnPlazo {
  /** Todas las que se pueden licitar hoy. */
  todas: readonly Fila[];
  /** Las de `todas` que casan con el texto y la etiqueta: sobre ellas filtra la pantalla. Si no se sabe cuáles, todas. */
  filas: readonly Fila[];
  cargando: boolean;
  /** La búsqueda por texto está en vuelo: `filas` es todavía la de antes. */
  buscando: boolean;
  error: unknown;
  reintentar: () => void;
  /** Vuelve a pedir la lista porque ha llegado sin Score; con él, `null`. */
  volverAPuntuar: (() => void) | null;
  /** Repite la búsqueda del texto y la etiqueta porque ha fallado, y `filas` está sin ella; si no, `null`. */
  volverABuscar: (() => void) | null;
}

const SIN_FILAS: readonly Fila[] = [];

/** Los ids que casan, siguiendo los cursores: el listado da 500 por página y aquí hacen falta todos. */
async function idsQueCasan(consulta: string, signal: AbortSignal): Promise<string[]> {
  const ids: string[] = [];
  let cursor: string | null | undefined;
  do {
    const params = new URLSearchParams(consulta);
    if (cursor) params.set("cursor", cursor);
    // En serie a propósito: el cursor de una página sale de la anterior.
    const pagina: LicitacionesCursorPage = await fetchWithAuth(`/api/v1/licitaciones/cursor?${params}`, { signal });
    ids.push(...pagina.items.map((item) => item.id_externo));
    cursor = pagina.next_cursor;
  } while (cursor);
  return ids;
}

/**
 * Lo que está en plazo, entero y con su Score. Lo que filtra y cuenta la pantalla sale
 * de aquí (ADR-014: es el conjunto completo, no una página). El texto y la etiqueta no:
 * los busca el servidor, que mira también en lo que la lista no trae.
 */
export function useEnPlazo({ q, etiqueta }: { q: string; etiqueta: string }): EnPlazo {
  const organizationId = useActiveOrganizationId();
  const resuelta = organizacionResuelta(organizationId);
  const lista = useQuery({
    queryKey: radarKeys.enPlazo(organizationId),
    queryFn: ({ signal }) =>
      fetchWithAuth<Schemas["EnPlazoResult"]>(conOrganizacion("/api/v1/licitaciones/en-plazo", organizationId), {
        signal,
      }),
    enabled: resuelta,
    staleTime: 5 * 60_000,
    meta: META_ERROR_EN_LINEA,
  });

  const buscar = Boolean(q || etiqueta);
  const consulta = conOrganizacion("", organizationId, {
    solo_abiertas: "true",
    cierre_desde: diaISO(),
    limit: "500",
    ...(q && { q }),
    ...(etiqueta && { etiqueta }),
  }).slice(1);
  const texto = useQuery({
    queryKey: radarKeys.enPlazo(organizationId, consulta),
    queryFn: ({ signal }) => idsQueCasan(consulta, signal),
    enabled: resuelta && buscar,
    staleTime: 5 * 60_000,
    placeholderData: (previo) => previo,
    meta: META_ERROR_EN_LINEA,
  });

  const items = lista.data?.items;
  const todas = useMemo(() => items?.map(aFila) ?? SIN_FILAS, [items]);
  const ids = buscar ? texto.data : undefined;
  const filas = useMemo(() => {
    if (!ids) return todas;
    const casan = new Set(ids);
    return todas.filter((fila) => casan.has(fila.id));
  }, [todas, ids]);

  return {
    todas,
    filas,
    cargando: !lista.data && !lista.error,
    buscando: buscar && (texto.isPending || texto.isPlaceholderData) && !texto.error,
    // Un refresco que falla con la lista ya en pantalla no la quita: solo el primero es un error.
    error: lista.data ? null : lista.error,
    reintentar: () => void lista.refetch(),
    volverAPuntuar: lista.data?.sin_score ? () => void lista.refetch() : null,
    volverABuscar: buscar && texto.error && !texto.data ? () => void texto.refetch() : null,
  };
}
