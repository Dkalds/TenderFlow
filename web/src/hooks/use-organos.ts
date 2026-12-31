"use client";

/**
 * Los órganos de contratación, se sigan o no: la lista de `/organos` y la ficha.
 *
 * Un órgano es su nombre plegado (`organo_norm`), el mismo en la lista, en la ficha y en
 * las cuentas del equipo: por ahí se cruza qué se sigue, sin plegar nada en el navegador.
 */
import { keepPreviousData, useInfiniteQuery, useQuery } from "@tanstack/react-query";

import { useCuentas, type Cuenta } from "@/hooks/use-cuentas";
import { useFilteredQuery } from "@/hooks/use-filtered-query";
import { organizacionResuelta, useActiveOrganizationId } from "@/hooks/use-organization";
import { apiGet, fetchWithAuth, urlApi, type ApiGetResult } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { filteredQueryKey, filteredQueryUrl, mergeFilteredParams } from "@/lib/filtered-query";
import { useFilterParams } from "@/lib/filters";
import { cuentaKeys, organoKeys } from "@/lib/query-keys";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";

export type OrganoFila = Schemas["OrganoFila"];
export type OrganoCifras = Schemas["OrganoCifras"];
export type FichaOrgano = Schemas["FichaOrgano"];
export type OrdenOrganos = "nombre" | "licitaciones" | "importe" | "abiertas" | "vencen" | "publicacion";

const RUTA = "/api/v1/organos";

/** Los órganos del ámbito, de página en página. `data.pages[0].total` son todos los que casan. */
export function useOrganos({
  buscar = "",
  orden,
  desc,
  porPagina = 50,
}: {
  buscar?: string;
  orden: OrdenOrganos;
  desc: boolean;
  porPagina?: number;
}) {
  const parametros = mergeFilteredParams(useFilterParams(), undefined, {
    ...(buscar && { organo_q: buscar }),
    orden,
    desc: String(desc),
    limit: String(porPagina),
  });
  return useInfiniteQuery({
    queryKey: filteredQueryKey(organoKeys.lista, RUTA, parametros),
    queryFn: ({ pageParam, signal }) =>
      fetchWithAuth<ApiGetResult<typeof RUTA>>(filteredQueryUrl(RUTA, { ...parametros, offset: String(pageParam) }), {
        signal,
      }),
    initialPageParam: 0,
    getNextPageParam: ({ offset, limit, total }) => (offset + limit < total ? offset + limit : undefined),
    placeholderData: keepPreviousData,
    meta: META_ERROR_EN_LINEA,
  });
}

/** Cuánto reúnen los diez primeros del ámbito. */
export function useRepartoOrganos() {
  return useFilteredQuery([...organoKeys.reparto], "/api/v1/organos/reparto", { meta: META_ERROR_EN_LINEA });
}

/** La ficha de un órgano por su nombre completo, o la del cliente por su cuenta. */
export function useFichaOrgano(cual: { organo: string } | { cuentaId: number } | null) {
  const organizationId = useActiveOrganizationId();
  return useQuery({
    queryKey: cuentaKeys.fichaOrgano(organizationId, cual ?? { organo: "" }),
    queryFn: ({ signal }) =>
      apiGet("/api/v1/organos/ficha", {
        params: {
          query: {
            organization_id: organizationId ?? undefined,
            ...(cual && "cuentaId" in cual ? { cuenta_id: cual.cuentaId } : { organo: cual?.organo }),
          },
        },
        signal,
      }),
    enabled: cual !== null && organizacionResuelta(organizationId),
    // Al dejar de seguir, la dirección pasa de la cuenta al órgano: es la misma ficha.
    // La de otra organización no vale: trae su nota, sus etiquetas y sus oportunidades.
    placeholderData: (previa: FichaOrgano | undefined, consulta) =>
      consulta?.queryKey[2] === organizationId &&
      cual &&
      "organo" in cual &&
      previa?.organos.some(({ organo }) => organo === cual.organo)
        ? previa
        : undefined,
    staleTime: 60_000,
    meta: META_ERROR_EN_LINEA,
  });
}

/**
 * Cómo contrata un órgano: quién le gana y cuándo publica. El endpoint admite el ámbito,
 * pero la ficha cuenta el órgano entero; con `como_ficha`, las mismas licitaciones que
 * el resto de sus cifras.
 */
export function useContratacionOrgano(organo: string) {
  return useQuery({
    queryKey: organoKeys.contratacion(organo),
    queryFn: ({ signal }) =>
      fetchWithAuth<Schemas["OrganoDetailResult"]>(
        urlApi("/api/v1/analytics/organos/{organo}", { organo }, { como_ficha: "true" }),
        { signal },
      ),
    staleTime: 5 * 60_000,
    meta: META_ERROR_EN_LINEA,
  });
}

const porOrgano = (cuentas: Cuenta[]) =>
  new Map(cuentas.flatMap((cuenta) => (cuenta.organos ?? []).map((organo) => [organo.organo_norm, cuenta] as const)));

/** Qué órganos sigue el equipo, y en qué cuenta está cada uno. Es una consulta, la use quien la use. */
export function useOrganosSeguidos() {
  return useCuentas(porOrgano);
}
