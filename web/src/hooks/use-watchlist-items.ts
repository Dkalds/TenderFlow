/**
 * Watchlist items — server-side favorites for individual licitaciones.
 *
 * Persists the "starred" state of a licitación (by `id_externo`) via
 * `/api/v1/watchlist/items`, replacing the previous `localStorage`-only
 * approach (ADR-014 §2: user state is server-side).
 *
 * Add/remove mutations use optimistic updates against the `["watchlist-items"]`
 * cache so the star toggle feels instantaneous, with rollback on failure.
 */
"use client";

import { useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { ApiError, apiGet, apiMutate } from "@/lib/api-client";
import { registrarEvento } from "@/lib/analytics";
import type { Schemas, WatchlistFavoriteCreated, WatchlistFavoriteItem } from "@/lib/api-types";
import { watchlistKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";

// Del contrato OpenAPI (la ruta ya declara su DTO) — antes duplicado a mano.
export type WatchlistItem = WatchlistFavoriteItem;

const WATCHLIST_ITEMS_KEY = watchlistKeys.items;

/**
 * Lo que se ha dejado de seguir en esta visita. La baja borra la fila con su nota, así que
 * volver a seguirlo —con «Deshacer» o con la estrella, desde cualquier pantalla— la repone.
 * Cambiar de cuenta recarga la página y lo vacía.
 */
const quitados = new Map<string, WatchlistItem>();

/** Build a placeholder item for optimistic inserts (enriched fields unknown yet). */
function buildOptimisticItem(idExterno: string): WatchlistItem {
  return {
    id_externo: idExterno,
    created_at: new Date().toISOString(),
    organization_id: null,
    visibility: null,
    titulo: null,
    organo_contratacion: null,
    importe: null,
    estado: null,
    fecha_publicacion: null,
    fecha_limite: null,
    admite_empresas: false,
    // Con su nota y sin esperar a la lista, si se acababa de quitar.
    ...quitados.get(idExterno),
    id: -Date.now(),
  };
}

interface MutationContext {
  previous: WatchlistItem[] | undefined;
}

let refresco: ReturnType<typeof setTimeout> | undefined;

/** Al seguir o dejar varias a la vez, la lista se vuelve a pedir una vez, con la última, y no con cada una. */
function refrescarConLaUltima(qc: QueryClient) {
  clearTimeout(refresco);
  // Aparte: mientras corre `onSettled`, la mutación todavía cuenta como pendiente.
  refresco = setTimeout(() => {
    if (qc.isMutating({ mutationKey: WATCHLIST_ITEMS_KEY })) return;
    void qc.invalidateQueries({ queryKey: WATCHLIST_ITEMS_KEY });
  });
}

async function cancelAndSnapshot(qc: QueryClient): Promise<WatchlistItem[] | undefined> {
  await qc.cancelQueries({ queryKey: WATCHLIST_ITEMS_KEY });
  return qc.getQueryData<WatchlistItem[]>(WATCHLIST_ITEMS_KEY);
}

/**
 * Máximo que admite la ruta. Con su defecto (500) los favoritos más antiguos
 * no llegaban: su estrella salía apagada y la pestaña Favoritos los omitía.
 *
 * shortcut: a partir de 2000 favoritos vuelve a pasar; el arreglo de fondo es
 * leer de `/follows`, que trae `total` (ADR-031).
 */
const MAX_FAVORITOS = 2000;

/**
 * `enabled` existe para `useSeguimiento`: el control «Seguir» instancia las
 * tres fuentes y sólo pide la que corresponde a su tipo de objetivo.
 */
export function useWatchlistItems({ enabled = true }: { enabled?: boolean } = {}) {
  return useQuery({
    queryKey: WATCHLIST_ITEMS_KEY,
    queryFn: () =>
      apiGet("/api/v1/watchlist/items", { params: { query: { limit: MAX_FAVORITOS } } }).then((r) => r.items),
    meta: { silent: true },
    enabled,
  });
}

const avisoDeNota = (idExterno: string) => `nota-${idExterno}`;

/**
 * Seguida ya está: si solo falla la nota, el aviso la guarda a la vista. Se va al reponerla, al
 * escribir otra, al dejar de seguirla o al cerrarlo.
 */
const reponerNota = (qc: QueryClient, idExterno: string, nota: string): Promise<unknown> =>
  guardarNota(idExterno, nota).catch(() =>
    toast.error("La sigues, pero no se pudo recuperar tu nota", {
      id: avisoDeNota(idExterno),
      description: nota,
      descriptionClassName: "max-h-40 overflow-y-auto",
      duration: Infinity,
      closeButton: true,
      action: {
        label: "Reintentar",
        onClick: (evento) => {
          // Sonner lo cerraría al pulsar, con la nota dentro y sin saber si se guardó.
          evento.preventDefault();
          void reponerNota(qc, idExterno, nota).then(() => refrescarConLaUltima(qc));
        },
      },
    }),
  );

export function useAddWatchlistItem() {
  const qc = useQueryClient();
  return useMutation<WatchlistFavoriteCreated, unknown, string>({
    mutationKey: WATCHLIST_ITEMS_KEY,
    mutationFn: async (idExterno: string) => {
      const creado = await apiMutate<WatchlistFavoriteCreated>("POST", "/api/v1/watchlist/items", {
        id_externo: idExterno,
      });
      const nota = quitados.get(idExterno)?.nota;
      if (nota) await reponerNota(qc, idExterno, nota);
      quitados.delete(idExterno);
      return creado;
    },
    onMutate: async (idExterno: string) => {
      await cancelAndSnapshot(qc);
      qc.setQueryData<WatchlistItem[]>(WATCHLIST_ITEMS_KEY, (old) => [buildOptimisticItem(idExterno), ...(old ?? [])]);
    },
    meta: { errorTitle: "No se pudo seguir la licitación", enBloque: true },
    // Solo la suya: volver a la lista de antes apagaría las demás que se siguen a la vez.
    onError: (_err, idExterno) => {
      qc.setQueryData<WatchlistItem[]>(WATCHLIST_ITEMS_KEY, (old) =>
        old?.filter((item) => item.id_externo !== idExterno || item.id > 0),
      );
    },
    // `POST /watchlist/items` devuelve `WatchlistFavoriteCreated`: trae el `id`
    // real pero NO los campos enriquecidos (titulo/importe/estado/fecha) que sí
    // devuelve el GET. Sustituir el item optimista entero los borraba de la
    // lista hasta que el invalidate de `onSettled` completaba — un frame con la
    // fila a medias. Por eso se fusiona en vez de reemplazar.
    onSuccess: (created: WatchlistFavoriteCreated, idExterno: string) => {
      qc.setQueryData<WatchlistItem[]>(WATCHLIST_ITEMS_KEY, (old) =>
        (old ?? []).map((item) => (item.id_externo === idExterno && item.id < 0 ? { ...item, ...created } : item)),
      );
      // El `id_externo` NO viaja al evento: identifica la licitación y, con
      // ella, el negocio del cliente. Lo que se mide es que alguien decidió
      // quedarse con una señal, no cuál.
      registrarEvento("licitacion_seguida", { accion: "seguir" });
    },
    onSettled: () => refrescarConLaUltima(qc),
  });
}

export function useRemoveWatchlistItem() {
  const qc = useQueryClient();
  return useMutation<void, unknown, string, MutationContext>({
    mutationKey: WATCHLIST_ITEMS_KEY,
    mutationFn: (idExterno: string) =>
      apiMutate<void>(
        "DELETE",
        // encodeURIComponent como en use-radar.ts: los id_externo de PLACSP
        // llevan espacios y barras (p.ej. "PA-S 2026/000058") y sin escapar
        // no forman una URL válida.
        `/api/v1/watchlist/items/${encodeURIComponent(idExterno)}`,
      ),
    onMutate: async (idExterno: string) => {
      const previous = await cancelAndSnapshot(qc);
      // Puede salir dos veces, la tuya y la que comparte alguien del equipo; con nota, la tuya.
      const suyas = previous?.filter((item) => item.id_externo === idExterno) ?? [];
      const quitado = suyas.find((item) => item.nota) ?? suyas[0];
      if (quitado) quitados.set(idExterno, quitado);
      qc.setQueryData<WatchlistItem[]>(WATCHLIST_ITEMS_KEY, (old) =>
        (old ?? []).filter((item) => item.id_externo !== idExterno),
      );
      return { previous };
    },
    meta: { errorTitle: "No se pudo dejar de seguir la licitación", enBloque: true },
    onError: (_err, idExterno, ctx) => {
      const donde = ctx?.previous?.findIndex((item) => item.id_externo === idExterno) ?? -1;
      if (donde < 0) return;
      qc.setQueryData<WatchlistItem[]>(WATCHLIST_ITEMS_KEY, (old) => old?.toSpliced(donde, 0, ctx!.previous![donde]));
    },
    // La otra mitad del par: sin ella, "500 seguimientos" no dice si la lista
    // crece o si la gente entra y sale de las mismas licitaciones.
    onSuccess: (_data, idExterno) => {
      toast.dismiss(avisoDeNota(idExterno));
      registrarEvento("licitacion_seguida", { accion: "dejar_de_seguir" });
    },
    onSettled: () => refrescarConLaUltima(qc),
  });
}

/** Tope de la nota personal; el mismo que valida `WatchlistNotaBody` en la API. */
export const MAX_NOTA_FAVORITO = 2000;

export interface NotaFavoritoInput {
  idExterno: string;
  /** Vacía (o solo espacios) borra la nota: es la forma de quitarla que ofrece la API. */
  nota: string;
}

type NotaFavorito = Schemas["WatchlistNotaBody"];

const guardarNota = (idExterno: string, nota: string | null) =>
  apiMutate<NotaFavorito>(
    "PUT",
    // Mismo escape que el DELETE: los `id_externo` de PLACSP llevan barras.
    `/api/v1/watchlist/items/${encodeURIComponent(idExterno)}/nota`,
    { nota },
  ).then((guardada) => {
    toast.dismiss(avisoDeNota(idExterno));
    return guardada;
  });

/**
 * Escribe o borra la nota **personal** de un favorito (CU-03, C6.6).
 *
 * Optimista como el alta y la baja: la nota aparece guardada al pulsar y, si
 * la API la rechaza, vuelve la anterior con un aviso. Un 404 no es un fallo de
 * red: la nota es de quien sigue el expediente, y un favorito que la
 * organización comparte pero que no sigues tú no la admite.
 */
export function useSetWatchlistNota() {
  const qc = useQueryClient();
  return useMutation<NotaFavorito, unknown, NotaFavoritoInput, MutationContext>({
    mutationFn: ({ idExterno, nota }) => guardarNota(idExterno, nota.trim() || null),
    onMutate: async ({ idExterno, nota }) => {
      const previous = await cancelAndSnapshot(qc);
      qc.setQueryData<WatchlistItem[]>(WATCHLIST_ITEMS_KEY, (old) =>
        (old ?? []).map((item) => (item.id_externo === idExterno ? { ...item, nota: nota.trim() || null } : item)),
      );
      return { previous };
    },
    meta: {
      errorTitle: "No se pudo guardar la nota",
      errorDescription: (error: unknown) =>
        error instanceof ApiError && error.status === 404
          ? "Solo puedes anotar los favoritos que sigues tú"
          : undefined,
    },
    onError: (_error, _input, ctx) => {
      qc.setQueryData(WATCHLIST_ITEMS_KEY, ctx?.previous);
    },
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: WATCHLIST_ITEMS_KEY });
    },
  });
}
