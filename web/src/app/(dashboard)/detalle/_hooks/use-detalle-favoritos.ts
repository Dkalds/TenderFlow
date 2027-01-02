"use client";

import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useHidratado } from "@/hooks/use-hidratado";
import { useSeguimiento } from "@/hooks/use-seguimiento";
import { apiMutate } from "@/lib/api-client";
import type { WatchlistFavoriteCreated } from "@/lib/api-types";
import { watchlistKeys } from "@/lib/query-keys";
import { getJSON, setJSON, remove as removeStored } from "@/lib/storage";
import { toast } from "@/lib/toast";

const LAST_VIEWED_KEY = "detalle_last_viewed";
const WATCHLIST_KEY = "detalle_watchlist";

function getWatchlist(): string[] {
  // Lado lector de la migración one-shot a servidor: la clave se vacía tras
  // subirla. Corrige el patrón ADR-014 §2, no es una instancia de él.
  // fdi-allow:client-state
  const raw = getJSON<unknown>(WATCHLIST_KEY, []);
  return Array.isArray(raw) ? raw.filter((id): id is string => typeof id === "string" && id.length > 0) : [];
}

export interface DetalleFavoritos {
  /** Sello de la última visita: alimenta el punto de «nueva» de cada fila. */
  lastViewed: number;
  /** El atajo «S»: lo dice en un aviso, porque se pulsa sin estar en la estrella. */
  toggleFavorite: (id: string, titulo?: string | null) => void;
  /** La barra de selección sigue en bloque: lo dice en un aviso, desde el que se deshace. Devuelve las que no se guardaron. */
  seguirVarias: (ids: readonly string[]) => Promise<readonly string[]>;
}

/**
 * Favoritos de /detalle: estado de servidor, marca de última visita y la
 * migración one-shot de la lista que vivía en `localStorage`.
 *
 * El estado de usuario es server-side (ADR-014 §2). Lo único que queda en el
 * navegador es el sello de la última visita, que es preferencia de lectura y no
 * un dato del que dependa nadie más.
 *
 * Seguir pasa por `useSeguimiento`, lo mismo que la estrella de cada fila
 * (`SeguirBoton`): el atajo «S» y la acción en bloque no pueden comportarse
 * distinto que el botón (ADR-031 §C).
 */
export function useDetalleFavoritos(): DetalleFavoritos {
  const queryClient = useQueryClient();
  const { seguir, dejar, sigue, alternar } = useSeguimiento("licitacion");

  const [visitaGuardada] = useState(() => getJSON<number>(LAST_VIEWED_KEY, 0));
  // El servidor no sabe cuándo fue la última visita: hasta hidratar, ninguna
  // fila se anuncia como nueva. Tampoco en la primera visita: marcarlas todas no
  // distingue ninguna.
  const lastViewed = useHidratado() && visitaGuardada ? visitaGuardada : Infinity;
  useEffect(() => {
    setJSON(LAST_VIEWED_KEY, Date.now());
  }, []);

  // Migración one-shot: favoritos que vivían sólo en localStorage pasan al
  // servidor (ADR-014 §2); sólo se quitan de localStorage los IDs confirmados
  // para no perder favoritos ante fallo de red o cierre de pestaña.
  useEffect(() => {
    const legacy = [...new Set(getWatchlist())];
    if (legacy.length === 0) return;

    void Promise.allSettled(
      legacy.map((id) =>
        apiMutate<WatchlistFavoriteCreated>("POST", "/api/v1/watchlist/items", {
          id_externo: id,
        }).then(() => id),
      ),
    ).then((resultados) => {
      const confirmados = new Set<string>();
      for (const resultado of resultados) {
        if (resultado.status === "fulfilled") confirmados.add(resultado.value);
      }
      if (confirmados.size === 0) return;

      const restantes = getWatchlist().filter((id) => !confirmados.has(id));
      if (restantes.length === 0) {
        removeStored(WATCHLIST_KEY);
      } else {
        // fdi-allow:client-state
        setJSON(WATCHLIST_KEY, restantes);
      }

      // La caché es global: aunque el usuario navegue a /mi-watchlist o /radar
      // antes de terminar la migración, esas pantallas necesitan el refresco.
      void queryClient.invalidateQueries({ queryKey: watchlistKeys.items });
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- migración única al montar
  }, []);

  // Deshacer no puede quitar las que ya se seguían, que además perderían su nota. Sin la lista
  // de favoritos no se sabe cuáles son, y no se ofrece.
  const sabeQueSigues = () => queryClient.getQueryData(watchlistKeys.items) !== undefined;

  return {
    lastViewed,
    toggleFavorite: (id, titulo) => {
      const seSabe = sabeQueSigues();
      const ahoraSigue = alternar(id);
      toast(ahoraSigue ? "Añadida a seguimiento" : "Dejaste de seguir", {
        description: titulo,
        // Explícito: alternar desde el aviso leería un estado ya cambiado.
        ...(seSabe && {
          action: { label: "Deshacer", onClick: () => void (ahoraSigue ? dejar(id) : seguir(id)) },
        }),
      });
    },
    seguirVarias: async (ids) => {
      const seSabe = sabeQueSigues();
      const nuevas = ids.filter((id) => !sigue(id));
      if (!nuevas.length) {
        toast.info(ids.length === 1 ? "Ya la seguías" : "Ya las seguías todas");
        return [];
      }
      const guardadas = await Promise.all(nuevas.map((id) => seguir(id)));
      const seguidas = nuevas.filter((_, i) => guardadas[i]);
      if (seguidas.length) {
        const cuantas = seguidas.length === nuevas.length ? seguidas.length : `${seguidas.length} de ${nuevas.length}`;
        toast.success(nuevas.length === 1 ? "Sigues 1 licitación más" : `Sigues ${cuantas} licitaciones más`, {
          ...(seSabe && { action: { label: "Deshacer", onClick: () => seguidas.forEach((id) => dejar(id)) } }),
        });
      }
      // Del fallo ya avisa la mutación.
      return nuevas.filter((_, i) => !guardadas[i]);
    },
  };
}
