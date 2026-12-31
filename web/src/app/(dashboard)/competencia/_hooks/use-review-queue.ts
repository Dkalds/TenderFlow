"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { apiMutate, fetchWithAuth, type ApiGetResult } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { empresasKeys } from "@/lib/query-keys";

/**
 * Cola de empresas dudosas, con ventana de deshacer: las que esperan y las que
 * ya decidió una regla.
 *
 * Lo que decide una persona no tiene inverso en la API: `POST
 * /empresas/reviews` vincula las adjudicaciones del alias, recalcula el
 * importe resuelto y, con él, las cuotas de Competencia. Solo se deshace por esa
 * vía lo que decidió una regla, y al hacerlo ya cuenta como decisión de persona.
 *
 * Lo que hace este hook es **retrasar la escritura**: la decisión sale de la
 * lista al instante (la cola responde como si ya estuviera hecha) pero no se
 * manda hasta que pasa la ventana. Deshacer dentro de ella cancela el envío,
 * así que no hay nada que revertir. Al desmontar se manda todo lo pendiente:
 * salir de la pantalla confirma, nunca descarta.
 */

export const UNDO_MS = 6000;

export type ReviewItem = Schemas["EmpresaReviewItem"];

/** Una decisión tomada y todavía no enviada. */
interface DecisionPendiente {
  ids: number[];
  accept: boolean;
}

/**
 * Qué parte de la cola se mira: lo que espera o lo que decidió una regla, todo
 * junto o solo lo que unió o lo que separó.
 */
export type EstadoRevision = "pendientes" | "automaticas" | "unidas" | "separadas";

/** Filas por página de la cola, y tope de `ids` que admite la API en una decisión. */
export const REVISIONES_POR_PAGINA = 100;

export type ConfidenceFilter = "all" | "safe" | "doubt";

/** Umbral por encima del cual un match se considera seguro. */
export const SAFE_SCORE = 0.9;

const mensajeOmitidas = (n: number) =>
  n === 1
    ? "Una empresa ya estaba decidida · se queda como estaba"
    : `${n} empresas ya estaban decididas · se quedan como estaban`;

export function useReviewQueue({
  enabled,
  estado = "pendientes",
  onCommitError,
}: {
  enabled: boolean;
  estado?: EstadoRevision;
  /** La escritura diferida no salió, o no entera: hay que decirlo con este mensaje. */
  onCommitError?: (mensaje: string) => void;
}) {
  const queryClient = useQueryClient();
  // La página es de una parte de la cola: al cambiar de parte se empieza por la primera.
  const [ventana, setVentana] = useState({ estado, pagina: 0 });
  const pagina = ventana.estado === estado ? ventana.pagina : 0;
  const setPagina = useCallback((n: number) => setVentana({ estado, pagina: n }), [estado]);
  const query = useQuery({
    queryKey: [...empresasKeys.reviews, estado, pagina],
    queryFn: () =>
      fetchWithAuth<ApiGetResult<"/api/v1/empresas/reviews">>(
        `/api/v1/empresas/reviews?limit=${REVISIONES_POR_PAGINA}&offset=${pagina * REVISIONES_POR_PAGINA}&estado=${estado}`,
      ),
    enabled,
    // Al pasar de página se queda la anterior mientras llega; al cambiar de parte
    // no, porque sus filas son otras y sus botones hacen otra cosa.
    placeholderData: (previa, consulta) =>
      consulta?.queryKey[empresasKeys.reviews.length] === estado ? previa : undefined,
    // El fallo se dice en la propia cola (PanelError): sin toast además.
    meta: META_ERROR_EN_LINEA,
  });
  const total = query.data?.total ?? 0;
  // Decidir vacía la cola: si la última página desaparece, se vuelve a la que quede.
  const ultima = Math.max(0, Math.ceil(total / REVISIONES_POR_PAGINA) - 1);
  if (query.data && !query.isPlaceholderData && pagina > ultima) setPagina(ultima);

  /** Ids ya decididos en esta sesión: fuera de la lista, aún sin escribir. */
  const [decididos, setDecididos] = useState<number[]>([]);
  const pendiente = useRef<DecisionPendiente | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const invalidar = useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: empresasKeys.reviews });
    void queryClient.invalidateQueries({ queryKey: empresasKeys.stats });
    void queryClient.invalidateQueries({ queryKey: empresasKeys.all });
  }, [queryClient]);

  /** Manda lo pendiente ahora mismo y cierra la ventana. */
  const confirmar = useCallback(async () => {
    const enVuelo = pendiente.current;
    if (timer.current) clearTimeout(timer.current);
    timer.current = null;
    pendiente.current = null;
    if (!enVuelo) return;
    try {
      // Todas en una petición: una por fila agotaba el límite por minuto y
      // dejaba sin guardar las últimas.
      const { omitidas } = await apiMutate<Schemas["ReviewsResolved"]>("POST", "/api/v1/empresas/reviews", enVuelo);
      if (omitidas.length) onCommitError?.(mensajeOmitidas(omitidas.length));
    } catch {
      // La fila ya había salido de la cola al decidir. Si la escritura falla,
      // vuelve: dejarla fuera daría por resuelto un match que sigue pendiente,
      // y esa mentira sólo se descubre al recargar.
      setDecididos((previos) => previos.filter((id) => !enVuelo.ids.includes(id)));
      onCommitError?.(
        enVuelo.ids.length === 1
          ? "No se pudo guardar la decisión · la fila vuelve a la cola"
          : "No se pudieron guardar todas las decisiones · las que faltan vuelven a la cola",
      );
    }
    invalidar();
  }, [invalidar, onCommitError]);

  // Salir de la pantalla no puede tragarse una decisión ya tomada: lo que está
  // en la ventana se manda, y no se espera la respuesta porque el componente
  // ya no está para recibirla.
  const confirmarRef = useRef(confirmar);
  useEffect(() => {
    confirmarRef.current = confirmar;
  }, [confirmar]);
  useEffect(
    () => () => {
      void confirmarRef.current();
    },
    [],
  );

  const decidir = useCallback(
    (ids: number[], accept: boolean) => {
      // Una decisión nueva cierra la ventana de la anterior: sólo se puede
      // deshacer la última, que es lo que anuncia el toast.
      void confirmar();
      setDecididos((previos) => [...previos, ...ids]);
      pendiente.current = { ids, accept };
      timer.current = setTimeout(() => {
        void confirmar();
      }, UNDO_MS);
    },
    [confirmar],
  );

  const deshacer = useCallback(() => {
    const enVuelo = pendiente.current;
    if (timer.current) clearTimeout(timer.current);
    timer.current = null;
    pendiente.current = null;
    if (!enVuelo) return;
    setDecididos((previos) => previos.filter((id) => !enVuelo.ids.includes(id)));
  }, []);

  const items = useMemo(
    () => (query.data?.items ?? []).filter((item) => !decididos.includes(item.id)),
    [query.data, decididos],
  );

  return { ...query, items, total, pagina, setPagina, decidir, deshacer };
}

/** Los matches del filtro de confianza pedido. */
export function filtrarPorConfianza(items: ReviewItem[], filtro: ConfidenceFilter): ReviewItem[] {
  if (filtro === "all") return items;
  return items.filter((item) => (filtro === "safe" ? (item.score ?? 0) >= SAFE_SCORE : (item.score ?? 0) < SAFE_SCORE));
}

/**
 * ¿El NIF de la fuente contradice al del candidato?
 *
 * Es la única alarma de la fila. El porcentaje de similitud tenía semáforo
 * propio (verde/ámbar/rojo) *además* de este, así que cada fila traía dos
 * juicios sobre lo mismo con dos códigos de color; y de los dos, el que
 * explica por qué el match es dudoso es este: dos NIF distintos casi nunca son
 * la misma empresa por mucho que el nombre coincida.
 */
export function nifEnConflicto(item: ReviewItem): boolean {
  return Boolean(item.nif && item.candidato_nif && item.nif !== item.candidato_nif);
}
