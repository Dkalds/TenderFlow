"use client";

/**
 * El expediente completo, por id.
 *
 * Existe porque la ficha de una oportunidad y el inspector de Detalle son la
 * misma licitación vista desde dos sitios: hasta 2026-09 el contenido del
 * expediente sólo vivía en `/detalle` y la oportunidad —donde se decide— sólo
 * enlazaba a él. Quien decidía miraba una pantalla y leía la otra.
 *
 * El tipo sale del esquema generado, no se copia a mano: un campo que la API
 * deje de enviar rompe el typecheck aquí y no la pantalla.
 */
import * as React from "react";
import { useQueries, useQuery } from "@tanstack/react-query";
import { organizacionResuelta, useActiveOrganizationId } from "@/hooks/use-organization";
import type { GoNoGoChecklist } from "@/hooks/use-pursuit-checklist";
import { apiMutate, fetchWithAuth } from "@/lib/api-client";
import { conOrganizacion } from "@/lib/utils";
import type {
  HistorialPropio,
  LicitacionDetail,
  MarcoDeLicitacion,
  NovedadesDeFicha,
  Schemas,
  SimilaresResult,
} from "@/lib/api-types";
import { licitacionKeys, radarKeys } from "@/lib/query-keys";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";

const LIMITE_SIMILARES = 5;

export function useLicitacion(id: string | null) {
  return useQuery({
    queryKey: licitacionKeys.detail(id ?? ""),
    queryFn: ({ signal }) =>
      fetchWithAuth<LicitacionDetail>(`/api/v1/licitaciones/${encodeURIComponent(id!)}`, { signal }),
    enabled: Boolean(id),
    // El expediente cambia con la pasada de ingesta (cada 4 h), no entre
    // pestañas: revalidar en cada foco sería tráfico sin información nueva.
    staleTime: 5 * 60 * 1000,
    meta: META_ERROR_EN_LINEA,
  });
}

/**
 * La puntuación de una sola licitación con el perfil de la organización activa
 * (`GET /analytics/scoring?ids=`), para la ficha abierta fuera de una lista que
 * ya la traiga. `puntuada` es `null` si el scoring no la conoce.
 *
 * Va aparte de la ficha, que no la espera: si falla, la ficha sale sin ella.
 * `tecnologia` es la que puntúa en la lista de al lado, para que las dos digan lo mismo.
 */
export function usePuntuacion(id: string | null, tecnologia?: string) {
  const organizationId = useActiveOrganizationId();
  return useQuery({
    queryKey: radarKeys.scoringBatch(organizationId, id ? [id] : [], tecnologia),
    queryFn: ({ signal }) =>
      fetchWithAuth<Schemas["ScoringResult"]>(
        conOrganizacion("/api/v1/analytics/scoring", organizationId, { ids: id!, ...(tecnologia && { tecnologia }) }),
        { signal },
      ),
    enabled: Boolean(id) && organizacionResuelta(organizationId),
    staleTime: 5 * 60_000,
    select: (respuesta) => ({
      puntuada: respuesta.opportunities?.find((item) => item.id_externo === id) ?? null,
      signals: respuesta.signals ?? null,
    }),
    meta: META_ERROR_EN_LINEA,
  });
}

/**
 * Las fichas de varios expedientes a la vez (el comparador de /detalle), con
 * la misma clave que `useLicitacion`: lo ya abierto no se vuelve a pedir. Una
 * consulta por id, en el mismo orden.
 */
export function useFichasLicitacion(ids: readonly string[]) {
  return useQueries({
    queries: ids.map((id) => ({
      queryKey: licitacionKeys.detail(id),
      queryFn: ({ signal }: { signal: AbortSignal }) =>
        fetchWithAuth<LicitacionDetail>(`/api/v1/licitaciones/${encodeURIComponent(id)}`, { signal }),
      staleTime: 5 * 60 * 1000,
      meta: META_ERROR_EN_LINEA,
    })),
  });
}

/**
 * Expedientes parecidos a este (`GET /licitaciones/{id}/similares`, C1.3).
 *
 * Existía sin ningún consumidor. La respuesta trae también el predecesor, pero
 * ése ya lo enseña la competencia esperada como incumbente; aquí se usan los
 * parecidos, con el `metodo` y el `n` que dicen cómo leerlos.
 */
export function useSimilares(id: string | null) {
  return useQuery({
    queryKey: licitacionKeys.similares(id ?? "", LIMITE_SIMILARES),
    queryFn: ({ signal }) =>
      fetchWithAuth<SimilaresResult>(
        `/api/v1/licitaciones/${encodeURIComponent(id!)}/similares?limit=${LIMITE_SIMILARES}`,
        { signal },
      ),
    enabled: Boolean(id),
    staleTime: 5 * 60 * 1000,
    meta: META_ERROR_EN_LINEA,
  });
}

/**
 * «¿Cumplo?» del expediente (`GET /licitaciones/{id}/checklist`).
 *
 * El mismo contraste que el checklist de una oportunidad, antes de abrirla.
 * Como allí, se contrasta con la capacidad de la organización activa: la
 * clave la lleva y la consulta espera a saber cuál es.
 */
export function useChecklistLicitacion(id: string | null) {
  const organizationId = useActiveOrganizationId();
  return useQuery({
    queryKey: [...licitacionKeys.checklist(id ?? ""), organizationId],
    queryFn: ({ signal }) =>
      fetchWithAuth<GoNoGoChecklist>(
        conOrganizacion(`/api/v1/licitaciones/${encodeURIComponent(id!)}/checklist`, organizationId),
        { signal },
      ),
    enabled: Boolean(id) && organizacionResuelta(organizationId),
    staleTime: 5 * 60 * 1000,
    meta: META_ERROR_EN_LINEA,
  });
}

/** Lo que tu organización ha ganado con el órgano y en el CPV del expediente. */
export function useHistorialPropio(id: string | null) {
  const organizationId = useActiveOrganizationId();
  return useQuery({
    queryKey: [...licitacionKeys.historialPropio(id ?? ""), organizationId],
    queryFn: ({ signal }) =>
      fetchWithAuth<HistorialPropio>(
        conOrganizacion(`/api/v1/licitaciones/${encodeURIComponent(id!)}/historial-propio`, organizationId),
        { signal },
      ),
    enabled: Boolean(id) && organizacionResuelta(organizationId),
    staleTime: 5 * 60 * 1000,
    meta: META_ERROR_EN_LINEA,
  });
}

/** Quién se presentó, con sus puntos y su oferta. Es dato de mercado: igual para todos. */
export function useLicitadores(id: string) {
  return useQuery({
    queryKey: licitacionKeys.licitadores(id),
    queryFn: ({ signal }) =>
      fetchWithAuth<Schemas["PuntuacionesActa"]>(`/api/v1/licitaciones/${encodeURIComponent(id)}/licitadores`, {
        signal,
      }),
    staleTime: 5 * 60 * 1000,
    meta: META_ERROR_EN_LINEA,
  });
}

/** Admitidos y vigencia del acuerdo marco o el SDA, y si tu organización está entre ellos. */
export function useMarco(id: string | null) {
  const organizationId = useActiveOrganizationId();
  return useQuery({
    queryKey: [...licitacionKeys.marco(id ?? ""), organizationId],
    queryFn: ({ signal }) =>
      fetchWithAuth<MarcoDeLicitacion>(
        conOrganizacion(`/api/v1/licitaciones/${encodeURIComponent(id!)}/marco`, organizationId),
        { signal },
      ),
    enabled: Boolean(id) && organizacionResuelta(organizationId),
    // `staleTime: 0` explícito (el QueryClient global aplica 5 min por defecto):
    // quien declara su NIF y vuelve a la ficha tiene que ver el cambio al instante.
    staleTime: 0,
    meta: META_ERROR_EN_LINEA,
  });
}

/**
 * Registra la visita a la ficha y devuelve qué cambió desde la anterior
 * (`POST /licitaciones/{id}/visita`).
 *
 * Una sola vez por expediente y montaje: la llamada mueve la marca, así que
 * repetirla —el doble efecto de StrictMode, un re-render— dejaría la franja
 * vacía. Un fallo no avisa: la franja es un añadido y sin ella la ficha
 * sigue entera.
 *
 * Por la misma razón, recargar la ficha borraba lo que había cambiado antes
 * de leerlo. Lo último con cambios se guarda en `sessionStorage` mientras
 * dure la pestaña: es caché de una respuesta, no estado de usuario (la marca
 * vive en servidor), y si el almacenamiento no está, la franja se comporta
 * como antes.
 */
export function useVisitaFicha(id: string): NovedadesDeFicha | null {
  const [visita, setVisita] = React.useState<NovedadesDeFicha | null>(null);
  const registrada = React.useRef<string | null>(null);
  React.useEffect(() => {
    if (registrada.current === id) return;
    registrada.current = id;
    const clave = `tf:novedades-ficha:${id}`;
    const guardada = leerNovedadesGuardadas(clave);
    setVisita(guardada);
    apiMutate<NovedadesDeFicha>("POST", `/api/v1/licitaciones/${encodeURIComponent(id)}/visita`)
      .then((respuesta) => {
        if (registrada.current !== id || !respuesta.desde || (respuesta.items ?? []).length === 0) return;
        setVisita(respuesta);
        try {
          sessionStorage.setItem(clave, JSON.stringify(respuesta));
        } catch {
          // Sin almacenamiento (modo privado, cuota): solo se pierde al recargar.
        }
      })
      .catch(() => undefined);
  }, [id]);
  return visita;
}

function leerNovedadesGuardadas(clave: string): NovedadesDeFicha | null {
  try {
    const texto = sessionStorage.getItem(clave);
    return texto ? (JSON.parse(texto) as NovedadesDeFicha) : null;
  } catch {
    return null;
  }
}
