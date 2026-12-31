"use client";

/**
 * F1.5 — cuentas objetivo: los clientes que **la organización** sigue.
 *
 * Una cuenta es un cliente con uno o varios órganos de contratación (v145): el
 * Ayuntamiento de Madrid contrata a través de seis órganos y ninguno se llama
 * así. Es el único «seguir un órgano» con efectos: avisa a todos los miembros
 * activos de las publicaciones nuevas de sus órganos y de sus contratos que
 * entran en los seis meses previos a su fin (`services/avisos_outbox.py`), y
 * entra en el cruce de las alertas de competidores («ha ganado en X, que
 * sigues»). `follows` también admite `target_type='organo'` (ADR-031 §A), pero
 * es personal y nada lo lee.
 *
 * Aquí se leen y se editan; seguir y dejar de seguir, con su vuelta atrás, van en
 * `use-seguir-organo.ts`.
 *
 * **Ámbito: la organización activa**, como las etiquetas. Sin
 * `organization_id` el backend resuelve la personal, y una cuenta creada ahí
 * sólo le avisa a quien la creó, que es lo contrario de una decisión de
 * equipo.
 *
 * Un `viewer` puede leer pero no escribir: la API responde 403 y el aviso de
 * error enseña su motivo. Las pantallas además esconden lo que no puede hacer
 * (`usePuedeEscribir`).
 */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiGet, apiMutate } from "@/lib/api-client";
import { conOrganizacion } from "@/lib/utils";
import type { Schemas } from "@/lib/api-types";
import { cuentaKeys } from "@/lib/query-keys";
import { useDebounce } from "@/hooks/use-debounce";
import { MIN_LONGITUD_BUSQUEDA } from "@/hooks/use-busqueda-global";
import { organizacionResuelta, useActiveOrganizationId } from "@/hooks/use-organization";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";

export type Cuenta = Schemas["CuentaObjetivo"];
export type CuentaOrgano = Schemas["CuentaOrgano"];
export type CuentasResumen = Schemas["CuentasResumen"];
export type CuentaResumen = Schemas["CuentaResumen"];
export type OrganoCandidato = Schemas["OrganoCandidato"];

/** La cartera de cuentas de la organización activa, ordenada por nombre. */
export function useCuentas<T = Cuenta[]>(select?: (cuentas: Cuenta[]) => T) {
  const organizationId = useActiveOrganizationId();
  return useQuery({
    select,
    queryKey: cuentaKeys.lista(organizationId),
    queryFn: () =>
      apiGet("/api/v1/cuentas", {
        params: { query: { organization_id: organizationId ?? undefined } },
      }),
    enabled: organizacionResuelta(organizationId),
    meta: META_ERROR_EN_LINEA,
  });
}

/**
 * Los cuatro números de cada cuenta, con el universo y la ventana de cada uno
 * (ADR-014). Va aparte de la lista: es más caro de calcular, y la lista no
 * tiene que esperarlo para pintarse.
 */
export function useCuentasResumen() {
  const organizationId = useActiveOrganizationId();
  return useQuery({
    queryKey: cuentaKeys.resumen(organizationId),
    queryFn: () =>
      apiGet("/api/v1/cuentas/resumen", {
        params: { query: { organization_id: organizationId ?? undefined } },
      }),
    enabled: organizacionResuelta(organizationId),
    staleTime: 60_000,
  });
}

/**
 * Órganos reales para añadir a una cuenta, con sus expedientes y la cuenta
 * que ya tiene cada uno. Es lo que evita la cuenta que no casa con nada: se
 * elige un órgano que existe en vez de escribir un nombre a ciegas.
 *
 * Mismo mínimo y mismo debounce que la paleta de búsqueda, y por lo mismo: el
 * campo pregunta en cada tecla, y con menos de tres caracteres cualquier
 * término casa con media tabla.
 */
export function useBuscarOrganos(termino: string) {
  const organizationId = useActiveOrganizationId();
  const q = useDebounce(termino.trim(), 250);
  const activa = q.length >= MIN_LONGITUD_BUSQUEDA;
  const query = useQuery({
    queryKey: cuentaKeys.buscarOrganos(organizationId, q),
    queryFn: ({ signal }) =>
      apiGet("/api/v1/cuentas/buscar-organos", {
        params: { query: { q, organization_id: organizationId ?? undefined } },
        signal,
      }),
    enabled: activa && organizacionResuelta(organizationId),
    // Mientras llega la respuesta del término nuevo se ven los candidatos del
    // anterior, que casi siempre siguen valiendo: vaciar la lista en cada
    // tecla la haría parpadear.
    placeholderData: keepPreviousData,
    staleTime: 60_000,
    retry: false,
    meta: { silent: true },
  });
  return {
    q,
    activa,
    /** El término tecleado aún no ha llegado al debounce. */
    pendiente: termino.trim() !== q,
    candidatos: activa ? (query.data ?? []) : [],
    isFetching: activa && query.isFetching,
    isError: activa && query.isError,
  };
}

export interface EdicionDeCuenta {
  cuentaId: number;
  nombre?: string;
  /** `null` borra la nota; ausente, no se toca. */
  nota?: string | null;
}

/** Renombra la cuenta o cambia su nota. */
export function useEditarCuenta() {
  const qc = useQueryClient();
  const organizationId = useActiveOrganizationId();

  return useMutation<Cuenta, unknown, EdicionDeCuenta>({
    mutationFn: ({ cuentaId, ...cambios }) =>
      apiMutate<Cuenta>("PATCH", conOrganizacion(`/api/v1/cuentas/${cuentaId}`, organizationId), cambios),
    meta: { errorTitle: "No se pudo guardar la cuenta" },
    onSettled: () => void qc.invalidateQueries({ queryKey: cuentaKeys.all }),
  });
}

/** Añade órganos a una cuenta, todo o nada. */
export function useAnadirOrganos() {
  const qc = useQueryClient();
  const organizationId = useActiveOrganizationId();

  return useMutation<Cuenta, unknown, { cuentaId: number; organos: string[] }>({
    mutationFn: ({ cuentaId, organos }) =>
      apiMutate<Cuenta>("POST", conOrganizacion(`/api/v1/cuentas/${cuentaId}/organos`, organizationId), { organos }),
    meta: { errorTitle: "No se pudieron añadir los órganos" },
    onSettled: () => void qc.invalidateQueries({ queryKey: cuentaKeys.all }),
  });
}
