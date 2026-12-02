/**
 * Seguimiento unificado — `/api/v1/follows` (ADR-031).
 *
 * Qué resuelve
 * ------------
 * «Seguir» estaba implementado tres veces: la estrella del expediente
 * (`use-watchlist-items`), el seguimiento de empresa (`use-empresas-watchlist`)
 * y el descarte del radar. Cada una con su hook, su caché y su forma de
 * fallar. Seguir un **órgano** o un **CPV** simplemente no existía, porque
 * habría hecho falta una cuarta y una quinta.
 *
 * Qué NO hace todavía
 * -------------------
 * **No sustituye a los tres hooks anteriores**, y eso es deliberado. ADR-031 §B
 * pone una condición antes de mover una sola lectura: que
 * `scripts/check_follows_paridad.py` dé cero diferencias contra producción.
 * Hasta entonces el backend mantiene `follows` al día por escritura doble y
 * cada pantalla sigue leyendo de su tabla. Mover la lectura antes convertiría
 * un fallo del backfill en favoritos que desaparecen.
 *
 * Así que hoy esto sirve para lo que antes no se podía hacer —seguir un CPV—, y
 * mañana, con la paridad medida, será también el camino de las otras tres. Por
 * eso el hook ya se escribe genérico en `target_type` en vez de uno por tipo:
 * el día de la migración no hay que reescribirlo.
 *
 * Los **órganos** no pasan por aquí desde la interfaz, aunque `organo` sea un
 * `target_type` válido. El seguimiento de órgano con efectos es la cuenta
 * objetivo de la organización (`use-cuentas.ts`, F1.5); una fila `organo` de
 * `follows` es personal y nada la lee. Hasta 2026-09-25 el botón del panel de
 * órgano de Mercado escribía aquí, no avisaba a nadie y aun así contaba como
 * `organo_seguido`.
 */
"use client";

import { useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";

import { apiGet, apiMutate } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { followKeys } from "@/lib/query-keys";

export { followKeys } from "@/lib/query-keys";

/** Enumeración cerrada de ADR-031 §A; la base la valida con un `CHECK`. */
export type TargetType = "licitacion" | "lote" | "empresa" | "organo" | "cpv";

/** Descartar es seguir con signo negativo, no otro concepto. */
export type FollowKind = "seguir" | "descartar";

/**
 * Forma base derivada del esquema generado (`FollowItem`), estrechando
 * `target_type` y `kind` a las uniones literales del dominio.
 */
export type Follow = Omit<Schemas["FollowItem"], "target_type" | "kind" | "user_key"> & {
  target_type: TargetType;
  kind: FollowKind;
  user_key?: string;
};

async function cancelarYFotografiar(
  qc: QueryClient,
  clave: readonly unknown[],
): Promise<Follow[] | undefined> {
  await qc.cancelQueries({ queryKey: clave });
  return qc.getQueryData<Follow[]>(clave);
}

export function useFollows(
  tipo: TargetType,
  kind: FollowKind = "seguir",
  { enabled = true }: { enabled?: boolean } = {},
) {
  return useQuery({
    queryKey: followKeys.lista(tipo, kind),
    queryFn: ({ signal }) =>
      apiGet("/api/v1/follows", { params: { query: { target_type: tipo, kind } }, signal }).then(
        (r) =>
          r.items.map(
            (item): Follow => ({
              ...item,
              target_type: item.target_type as TargetType,
              kind: item.kind as FollowKind,
            }),
          ),
      ),
    // `silent`: que no se siga un órgano no es un error que merezca un toast
    // rojo tapando la pantalla; el control se queda sin marcar y ya.
    meta: { silent: true },
    enabled,
  });
}

interface Contexto {
  previo: Follow[] | undefined;
}

export function useSeguir(tipo: TargetType, kind: FollowKind = "seguir") {
  const qc = useQueryClient();
  const clave = followKeys.lista(tipo, kind);

  return useMutation<Follow, unknown, string, Contexto>({
    mutationFn: (targetId: string) =>
      apiMutate<Follow>("POST", "/api/v1/follows", {
        target_type: tipo,
        target_id: targetId,
        kind,
      }),
    onMutate: async (targetId: string) => {
      const previo = await cancelarYFotografiar(qc, clave);
      // Optimista: el control se marca en el mismo frame del clic. El `id`
      // negativo es el mismo truco que `use-watchlist-items` — no colisiona
      // con ningún id real y se sustituye al confirmar.
      qc.setQueryData<Follow[]>(clave, (viejo) => [
        {
          id: -Date.now(),
          target_type: tipo,
          target_id: targetId,
          kind,
          visibility: "private",
          created_at: new Date().toISOString(),
        },
        ...(viejo ?? []),
      ]);
      return { previo };
    },
    meta: { errorTitle: "No se pudo guardar el seguimiento" },
    onError: (_err, _targetId, ctx) => {
      qc.setQueryData(clave, ctx?.previo);
    },
    // Sin telemetría. Emitía `organo_seguido` con cualquier `kind: "seguir"`
    // —también con un CPV—, y ese evento mide si se trabaja por cuentas: lo
    // emite `use-cuentas.ts`, que es donde seguir un órgano tiene efecto. Si un
    // tipo de aquí necesita medirse, será con su propio evento.
    onSettled: () => void qc.invalidateQueries({ queryKey: clave }),
  });
}

export function useDejarDeSeguir(tipo: TargetType, kind: FollowKind = "seguir") {
  const qc = useQueryClient();
  const clave = followKeys.lista(tipo, kind);

  return useMutation<void, unknown, string, Contexto>({
    mutationFn: (targetId: string) =>
      apiMutate<void>(
        "DELETE",
        `/api/v1/follows/${tipo}/${encodeURIComponent(targetId)}?kind=${kind}`,
      ),
    onMutate: async (targetId: string) => {
      const previo = await cancelarYFotografiar(qc, clave);
      qc.setQueryData<Follow[]>(clave, (viejo) =>
        (viejo ?? []).filter((f) => f.target_id !== targetId),
      );
      return { previo };
    },
    meta: { errorTitle: "No se pudo dejar de seguir" },
    onError: (_err, _targetId, ctx) => {
      qc.setQueryData(clave, ctx?.previo);
    },
    onSettled: () => void qc.invalidateQueries({ queryKey: clave }),
  });
}
