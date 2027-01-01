"use client";

import { useEffect, useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useMetaFilters } from "@/hooks/use-meta-filters";
import { organizacionResuelta, useActiveOrganizationId } from "@/hooks/use-organization";
import { fetchWithAuth } from "@/lib/api-client";
import type { LicitacionesCursorPage, Schemas } from "@/lib/api-types";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { radarKeys } from "@/lib/query-keys";
import { conOrganizacion, diaISO } from "@/lib/utils";
import { aFila, type Columna, type Fila, type LicitacionEnPlazo } from "../_lib/en-plazo/filtros";
import type { Casan } from "../_lib/en-plazo/repartos";

export interface EnPlazo {
  /** Todas las que se pueden licitar ahora mismo. */
  todas: readonly Fila[];
  /** Las de `todas` que casan con el texto y la etiqueta: sobre ellas filtra la pantalla. Si no se sabe cuáles, todas. */
  filas: readonly Fila[];
  /** Las que casan con el texto y la etiqueta: `null`, sin ellos o si no se sabe. */
  casan: Casan;
  /** De qué comunidad es cada provincia. */
  comunidadDe: ReadonlyMap<string, string>;
  /** El nombre de cada grupo de CPV que sale en la lista. */
  gruposCpv: ReadonlyMap<string, string>;
  cargando: boolean;
  /** La búsqueda por texto está en vuelo: `filas` es todavía la de antes. */
  buscando: boolean;
  error: unknown;
  reintentar: () => void;
  /** Las columnas que no se han podido calcular: la lista ha llegado sin ellas. Se piden otra vez con `reintentar`. */
  faltan: readonly Columna[];
  /** Repite la búsqueda del texto y la etiqueta porque ha fallado, y `filas` está sin ella; si no, `null`. */
  volverABuscar: (() => void) | null;
}

const SIN_LICITACIONES: readonly LicitacionEnPlazo[] = [];
/** El plazo más largo que admite `setTimeout`. */
const ESPERA_MAXIMA = 2 ** 31 - 1;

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

/** Las licitaciones en plazo que casan con un texto y una etiqueta. Las busca el servidor, que mira también en lo que la lista no trae. */
export function useCasan({ q, etiqueta }: { q: string; etiqueta: string }) {
  const organizationId = useActiveOrganizationId();
  const consulta = conOrganizacion("", organizationId, {
    solo_abiertas: "true",
    cierre_desde: diaISO(),
    limit: "500",
    ...(q && { q }),
    ...(etiqueta && { etiqueta }),
  }).slice(1);
  return useQuery({
    queryKey: radarKeys.enPlazo(organizationId, consulta),
    queryFn: ({ signal }) => idsQueCasan(consulta, signal),
    enabled: organizacionResuelta(organizationId) && Boolean(q || etiqueta),
    staleTime: 5 * 60_000,
    placeholderData: (previo) => previo,
    meta: META_ERROR_EN_LINEA,
  });
}

/** De qué comunidad es cada provincia: el catálogo y, por las que no nombra, los propios datos. */
function useComunidadDe(items: readonly LicitacionEnPlazo[]): ReadonlyMap<string, string> {
  const catalogo = useMetaFilters().data?.provincia;
  return useMemo(() => {
    const comunidadDe = new Map<string, string>();
    for (const { provincia, ccaa } of items) if (provincia && ccaa) comunidadDe.set(provincia, ccaa);
    for (const { nombre, ccaa } of catalogo ?? []) comunidadDe.set(nombre, ccaa);
    return comunidadDe;
  }, [items, catalogo]);
}

/** Las que siguen en plazo a esta hora: la que cierra hoy a las 13:00 deja la lista a las 13:00. */
function useSinCerrar(filas: readonly Fila[]): readonly Fila[] {
  const [ahora, setAhora] = useState(() => Date.now());
  const abiertas = useMemo(() => filas.filter(({ cierra }) => cierra == null || cierra > ahora), [filas, ahora]);
  const proximo = abiertas.reduce((minimo, { cierra }) => Math.min(minimo, cierra ?? Infinity), Infinity);
  useEffect(() => {
    if (proximo === Infinity) return;
    const espera = Math.min(Math.max(0, proximo - Date.now()), ESPERA_MAXIMA);
    const reloj = setTimeout(() => setAhora(Date.now()), espera);
    return () => clearTimeout(reloj);
  }, [proximo, ahora]);
  return abiertas;
}

/**
 * Lo que está en plazo, entero y con su Score. Lo que filtra y cuenta la pantalla sale
 * de aquí (ADR-014: es el conjunto completo, no una página). El texto y la etiqueta no.
 */
export function useEnPlazo({ q, etiqueta }: { q: string; etiqueta: string }): EnPlazo {
  const organizationId = useActiveOrganizationId();
  const lista = useQuery({
    queryKey: radarKeys.enPlazo(organizationId),
    queryFn: ({ signal }) =>
      fetchWithAuth<Schemas["EnPlazoResult"]>(conOrganizacion("/api/v1/licitaciones/en-plazo", organizationId), {
        signal,
      }),
    enabled: organizacionResuelta(organizationId),
    staleTime: 5 * 60_000,
    meta: META_ERROR_EN_LINEA,
  });
  const buscar = Boolean(q || etiqueta);
  const texto = useCasan({ q, etiqueta });
  const queryClient = useQueryClient();
  // Con la primera petición todavía en vuelo, `refetch` a secas se queda esperándola.
  const reintentar = async () => {
    await queryClient.cancelQueries({ queryKey: radarKeys.enPlazo(organizationId), exact: true });
    await lista.refetch();
  };

  const items = lista.data?.items ?? SIN_LICITACIONES;
  const comunidadDe = useComunidadDe(items);
  const grupos = lista.data?.grupos_cpv;
  const gruposCpv = useMemo(() => new Map(grupos?.map(({ codigo, nombre }) => [codigo, nombre])), [grupos]);
  const publicadas = useMemo(() => {
    const provincias = new Map<string, Set<string>>();
    for (const [provincia, ccaa] of comunidadDe) {
      provincias.set(ccaa, (provincias.get(ccaa) ?? new Set()).add(provincia));
    }
    return items.map((lic) => aFila(lic, lic.ccaa ? provincias.get(lic.ccaa) : undefined));
  }, [items, comunidadDe]);
  const todas = useSinCerrar(publicadas);
  const { sin_score: sinScore, sin_pliegos: sinPliegos } = lista.data ?? {};
  const faltan = useMemo<Columna[]>(
    () => [...(sinScore ? (["score"] as const) : []), ...(sinPliegos ? (["pliegos", "certificaciones"] as const) : [])],
    [sinScore, sinPliegos],
  );
  const ids = buscar ? texto.data : undefined;
  const casan = useMemo(() => (ids ? new Set(ids) : null), [ids]);
  const filas = useMemo(() => (casan ? todas.filter((fila) => casan.has(fila.id)) : todas), [todas, casan]);

  return {
    todas,
    filas,
    casan,
    comunidadDe,
    gruposCpv,
    cargando: !lista.data && !lista.error,
    buscando: buscar && (texto.isPending || texto.isPlaceholderData) && !texto.error,
    // Un refresco que falla con la lista ya en pantalla no la quita: solo el primero es un error.
    error: lista.data ? null : lista.error,
    reintentar: () => void reintentar(),
    faltan,
    volverABuscar: buscar && texto.error && !texto.data ? () => void texto.refetch() : null,
  };
}
