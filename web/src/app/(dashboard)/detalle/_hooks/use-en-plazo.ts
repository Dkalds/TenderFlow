"use client";

import { useEffect, useMemo, useState } from "react";
import { useQuery, useQueryClient, type QueryKey } from "@tanstack/react-query";
import { useMetaFilters } from "@/hooks/use-meta-filters";
import { organizacionResuelta, useActiveOrganizationId } from "@/hooks/use-organization";
import { fetchWithAuth } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import type { Plazo } from "@/lib/plazo-licitaciones";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { licitacionesKeys, radarKeys } from "@/lib/query-keys";
import { conOrganizacion } from "@/lib/utils";
import { delPlazo, filasDe } from "../_lib/en-plazo/cerradas";
import { aFila, type Columna, type Fila } from "../_lib/en-plazo/filtros";
import type { Casan } from "../_lib/en-plazo/repartos";

export interface EnPlazo {
  /** Todas las del plazo que se enseña: las que se pueden licitar ahora mismo, las que ya no o las dos. */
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
  /** Son las cerradas, y no se sabe cuáles han cerrado hoy: lo dicen las que estaban en plazo, que han fallado. */
  sinLasDeHoy: boolean;
  /** Las columnas que no se han podido calcular: la lista ha llegado sin ellas. Se piden otra vez con `reintentar`. */
  faltan: readonly Columna[];
  /** Repite la búsqueda del texto y la etiqueta porque ha fallado, y `filas` está sin ella; si no, `null`. */
  volverABuscar: (() => void) | null;
}

const SIN_FILAS: readonly Fila[] = [];
/** El plazo más largo que admite `setTimeout`. */
const ESPERA_MAXIMA = 2 ** 31 - 1;

/** Las licitaciones que casan con un texto y una etiqueta. Las busca el servidor, que mira también en lo que la lista no trae. */
export function useCasan({ q, etiqueta }: { q: string; etiqueta: string }, plazo: Plazo) {
  const organizationId = useActiveOrganizationId();
  const consulta = conOrganizacion("", organizationId, {
    ...(plazo === "abiertas" && { en_plazo: "true" }),
    ...(q && { q }),
    ...(etiqueta && { etiqueta }),
  }).slice(1);
  return useQuery({
    queryKey: radarKeys.enPlazo(organizationId, consulta),
    queryFn: async ({ signal }) =>
      (await fetchWithAuth<Schemas["IdsDelListado"]>(`/api/v1/licitaciones/ids?${consulta}`, { signal })).ids,
    enabled: organizacionResuelta(organizationId) && Boolean(q || etiqueta),
    staleTime: 5 * 60_000,
    placeholderData: (previo) => previo,
    meta: META_ERROR_EN_LINEA,
  });
}

/** Las que ya no están en plazo, cuando se piden: son varios megas, y con las abiertas delante no hacen falta. */
function useFueraDePlazo(enabled: boolean) {
  return useQuery({
    queryKey: licitacionesKeys.fueraDePlazo,
    queryFn: async ({ signal }) => {
      const datos = await fetchWithAuth<Schemas["FueraDePlazo"]>("/api/v1/licitaciones/fuera-de-plazo", { signal });
      return { filas: await filasDe(datos), gruposCpv: datos.grupos_cpv };
    },
    enabled,
    // Cambian con la ingesta, que es diaria.
    staleTime: 60 * 60_000,
    // Comparar decenas de miles con las de antes cuesta más que volver a montarlas.
    structuralSharing: false,
    meta: META_ERROR_EN_LINEA,
  });
}

/** Las filas con las provincias de su comunidad: las del catálogo y, por las que no nombra, las suyas. */
function useConProvincias(sueltas: readonly Fila[]) {
  const catalogo = useMetaFilters().data?.provincia;
  return useMemo(() => {
    const comunidadDe = new Map<string, string>();
    for (const { provincia, ccaa } of sueltas.map(({ lic }) => lic)) {
      if (provincia && ccaa) comunidadDe.set(provincia, ccaa);
    }
    for (const { nombre, ccaa } of catalogo ?? []) comunidadDe.set(nombre, ccaa);
    const provincias = new Map<string, Set<string>>();
    for (const [provincia, ccaa] of comunidadDe) {
      provincias.set(ccaa, (provincias.get(ccaa) ?? new Set()).add(provincia));
    }
    const filas = sueltas.map((fila) => ({
      ...fila,
      provincias: provincias.get(fila.lic.ccaa ?? "") ?? fila.provincias,
    }));
    return { comunidadDe, filas };
  }, [sueltas, catalogo]);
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
 * Lo que se enseña, entero: lo que está en plazo, con su Score, y si se pide, lo que ya no.
 * Lo que filtra y cuenta la pantalla sale de aquí (ADR-014: es el conjunto completo, no una
 * página). El texto y la etiqueta no. `hoy`, en días desde 1970.
 */
export function useEnPlazo({ q, etiqueta }: { q: string; etiqueta: string }, plazo: Plazo, hoy: number): EnPlazo {
  const organizationId = useActiveOrganizationId();
  // También con las cerradas: dicen cuáles están todavía en plazo, y volver a ellas es inmediato.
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
  const fuera = useFueraDePlazo(plazo !== "abiertas");
  const buscar = Boolean(q || etiqueta);
  const texto = useCasan({ q, etiqueta }, plazo);
  const queryClient = useQueryClient();
  // Con la primera petición todavía en vuelo, `refetch` a secas se queda esperándola.
  const repetir = async (queryKey: QueryKey, refetch: () => Promise<unknown>) => {
    await queryClient.cancelQueries({ queryKey, exact: true });
    await refetch();
  };

  const items = lista.data?.items;
  const enPlazo = useConProvincias(useMemo(() => items?.map((lic) => aFila(lic)) ?? SIN_FILAS, [items]));
  const fueraDePlazo = useConProvincias(fuera.data?.filas ?? SIN_FILAS);
  const abiertas = useSinCerrar(enPlazo.filas);
  const todas = useMemo(
    () => delPlazo(plazo, { filas: enPlazo.filas, abiertas }, fueraDePlazo.filas, hoy),
    [plazo, enPlazo.filas, abiertas, fueraDePlazo.filas, hoy],
  );
  const comunidadDe = useMemo(
    () => new Map([...fueraDePlazo.comunidadDe, ...enPlazo.comunidadDe]),
    [fueraDePlazo.comunidadDe, enPlazo.comunidadDe],
  );
  const grupos = lista.data?.grupos_cpv;
  const otrosGrupos = fuera.data?.gruposCpv;
  const gruposCpv = useMemo(
    () =>
      new Map([
        ...Object.entries(otrosGrupos ?? {}),
        ...(grupos ?? []).map(({ codigo, nombre }) => [codigo, nombre] as const),
      ]),
    [grupos, otrosGrupos],
  );
  const { sin_score: sinScore, sin_pliegos: sinPliegos, sin_negocio: sinNegocio } = lista.data ?? {};
  const faltan = useMemo<Columna[]>(
    () =>
      plazo === "cerradas"
        ? []
        : [
            ...(sinScore ? (["score"] as const) : []),
            ...(sinPliegos ? (["pliegos", "certificaciones"] as const) : []),
            ...(sinNegocio ? (["basados", "basados_organo"] as const) : []),
          ],
    [plazo, sinScore, sinPliegos, sinNegocio],
  );
  const ids = buscar ? texto.data : undefined;
  const casan = useMemo(() => (ids ? new Set(ids) : null), [ids]);
  const filas = useMemo(() => (casan ? todas.filter((fila) => casan.has(fila.id)) : todas), [todas, casan]);

  // Las que hacen falta para lo que se enseña: «todas» no lo son hasta que están las dos.
  const lasAbiertas = { consulta: lista, clave: radarKeys.enPlazo(organizationId) as QueryKey };
  const hacenFalta = [
    ...(plazo === "cerradas" ? [] : [lasAbiertas]),
    ...(plazo === "abiertas" ? [] : [{ consulta: fuera, clave: licitacionesKeys.fueraDePlazo as QueryKey }]),
  ];
  // Un refresco que falla con la lista ya en pantalla no la quita: solo el primero es un error.
  const error = hacenFalta.find(({ consulta }) => !consulta.data && consulta.error)?.consulta.error ?? null;
  const sinLasDeHoy = plazo === "cerradas" && !lista.data && lista.error != null;

  return {
    todas,
    filas,
    casan,
    comunidadDe,
    gruposCpv,
    cargando: error == null && hacenFalta.some(({ consulta }) => !consulta.data),
    buscando: buscar && (texto.isPending || texto.isPlaceholderData) && !texto.error,
    error,
    reintentar: () => {
      // Con las columnas que faltan la lista está, y aun así se vuelve a pedir.
      const fallidas = hacenFalta.filter(({ consulta }) => !consulta.data || consulta === lista);
      if (sinLasDeHoy) fallidas.push(lasAbiertas);
      for (const { consulta, clave } of fallidas) void repetir(clave, () => consulta.refetch());
    },
    sinLasDeHoy,
    faltan,
    volverABuscar: buscar && texto.error && !texto.data ? () => void texto.refetch() : null,
  };
}
