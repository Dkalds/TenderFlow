"use client";

/**
 * Lo que la consola del Investigador recuerda: los ajustes de «Opciones
 * avanzadas» (en este navegador) y las consultas recientes (en la cuenta).
 *
 * Las consultas recientes viven en servidor (`/api/v1/me/consultas-recientes`)
 * desde 2026-11: antes solo estaban en el `localStorage` de cada navegador y
 * no viajaban a otro dispositivo. `localStorage` sigue siendo su caché —se ve
 * la lista al instante, y si la API no responde se queda la última conocida— y
 * la primera vez que la cuenta llega vacía se sube lo que este navegador
 * recordaba, una sola vez.
 *
 * Se lee de `localStorage` **tras el montaje**, nunca durante el render: leerlo
 * antes rompía la hidratación. `lista` dice cuándo ya se leyó, para que quien
 * busca espere a los ajustes guardados en vez de pedir primero con los de por
 * defecto y otra vez con los suyos.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { apiGet, apiMutate } from "@/lib/api-client";
import { useSession } from "@/lib/auth";
import type { Schemas } from "@/lib/api-types";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { investigadorKeys } from "@/lib/query-keys";
import {
  DEFAULT_CONFIG,
  MAX_HISTORY,
  historialSubido,
  loadConfig,
  loadHistory,
  marcarHistorialSubido,
  saveConfig,
  saveHistory,
} from "../_lib/config-storage";
import type { InvestigadorConfig } from "../_lib/types";

type ConsultasRecientes = Schemas["ConsultasRecientes"];

const RUTA = "/api/v1/me/consultas-recientes";

export interface AjustesInvestigador {
  config: InvestigadorConfig;
  /** Los ajustes guardados ya se han leído. */
  lista: boolean;
  updateConfig: (patch: Partial<InvestigadorConfig>) => void;
  history: string[];
  addHistory: (consulta: string) => void;
}

/** `consulta` arriba, sin repetirla, con el tope de la lista. */
export function arriba(consulta: string, lista: readonly string[]): string[] {
  return [consulta, ...lista.filter((h) => h !== consulta)].slice(0, MAX_HISTORY);
}

function apuntar(consulta: string): Promise<ConsultasRecientes> {
  return apiMutate<ConsultasRecientes>("POST", RUTA, { consulta });
}

const suscripcionVacia = () => () => undefined;

export function useAjustes(): AjustesInvestigador {
  const queryClient = useQueryClient();
  const { user } = useSession();
  const identidad = user?.user_id != null ? String(user.user_id) : (user?.email ?? null);
  const identidadRef = useRef<string | null>(identidad);
  const lista = useSyncExternalStore(
    suscripcionVacia,
    () => true,
    () => false,
  );
  const [configGuardada, setConfigGuardada] = useState<InvestigadorConfig | null>(null);
  const config = useMemo(
    () => configGuardada ?? (lista ? loadConfig() : DEFAULT_CONFIG),
    [configGuardada, lista],
  );
  const [cacheOverride, setCacheOverride] = useState<{ identidad: string; items: string[] } | null>(null);
  // Sin identidad resuelta no se lee caché local de ninguna cuenta: evita
  // mostrar búsquedas de otro usuario en un navegador compartido.
  const cache = useMemo(() => {
    if (!lista || !identidad) return [];
    if (cacheOverride?.identidad === identidad) return cacheOverride.items;
    return loadHistory(identidad);
  }, [lista, identidad, cacheOverride]);
  // Para `addHistory`, que tiene que ser estable: `use-investigador` lo llama
  // desde un efecto que depende de él.
  const cacheRef = useRef<string[]>([]);

  useEffect(() => {
    identidadRef.current = identidad;
    cacheRef.current = cache;
  }, [identidad, cache]);

  const historialKey = useMemo(() => [...investigadorKeys.historial, identidad] as const, [identidad]);

  // Un fallo no se anuncia: la lista que se ve es la de la caché.
  const servidor = useQuery({
    queryKey: historialKey,
    queryFn: () => apiGet(RUTA),
    enabled: identidad !== null,
    meta: META_ERROR_EN_LINEA,
  });
  const delServidor = servidor.data?.consultas;

  const subiendo = useRef(false);
  useEffect(() => {
    if (!delServidor || !lista || !identidad || subiendo.current) return;
    if (delServidor.length === 0 && cache.length > 0 && !historialSubido(identidad)) {
      // La primera vez, lo que recordaba este navegador pasa a la cuenta, de la
      // más antigua a la más reciente para conservar el orden. Si falla, se
      // reintenta en la próxima visita: la caché no se ha tocado.
      const destino = identidad;
      subiendo.current = true;
      void [...cache]
        .reverse()
        .reduce<Promise<ConsultasRecientes | null>>((previa, c) => previa.then(() => apuntar(c)), Promise.resolve(null))
        .then((final) => {
          marcarHistorialSubido(destino);
          if (final) queryClient.setQueryData([...investigadorKeys.historial, destino], final);
        })
        .catch(() => undefined)
        .finally(() => {
          subiendo.current = false;
        });
      return;
    }
    marcarHistorialSubido(identidad);
    cacheRef.current = delServidor;
    saveHistory(delServidor, identidad);
  }, [delServidor, cache, identidad, lista, queryClient]);

  const updateConfig = useCallback((patch: Partial<InvestigadorConfig>) => {
    setConfigGuardada((prev) => {
      const next = { ...(prev ?? loadConfig()), ...patch };
      saveConfig(next);
      return next;
    });
  }, []);

  const { mutate } = useMutation({
    mutationFn: ({ consulta }: { consulta: string; destino: string }) => apuntar(consulta),
    onSuccess: (data, { destino }) => {
      queryClient.setQueryData([...investigadorKeys.historial, destino], data);
    },
    meta: META_ERROR_EN_LINEA,
  });

  const addHistory = useCallback(
    (consulta: string) => {
      const idActual = identidadRef.current;
      if (!idActual) return;
      const siguiente = arriba(consulta, cacheRef.current);
      // Se ve al momento; la respuesta del servidor la sustituye (normaliza espacios).
      queryClient.setQueryData<ConsultasRecientes>(
        [...investigadorKeys.historial, idActual],
        (previa) => ({
          consultas: arriba(consulta, previa?.consultas ?? cacheRef.current),
        }),
      );
      saveHistory(siguiente, idActual);
      setCacheOverride({ identidad: idActual, items: siguiente });
      cacheRef.current = siguiente;
      mutate({ consulta, destino: idActual });
    },
    [queryClient, mutate],
  );

  return { config, lista, updateConfig, history: identidad ? (delServidor ?? cache) : [], addHistory };
}
