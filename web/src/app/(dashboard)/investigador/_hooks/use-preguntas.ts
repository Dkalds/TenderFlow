"use client";

/**
 * `/api/v1/investigador/preguntar`: si está encendido, y la respuesta a una
 * frase o a una ficha corregida.
 */

import { keepPreviousData, useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { registrarEvento } from "@/lib/analytics";
import { apiGet, fetchBlobWithAuth, fetchWithAuth } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { investigadorKeys } from "@/lib/query-keys";
import { compactar, type Contrato, type Ficha } from "../_lib/ficha";

export type Respuesta = Schemas["RespuestaInvestigador"];

/** Frases anteriores que admite la API. */
export const MAX_ANTERIORES = 5;
/** Lo mínimo que la API acepta como frase; por debajo se busca como palabras. */
export const MIN_FRASE = 3;
const TANDA = 20;
/** Con margen para una API que arranca en frío: agotarlo busca por palabras aunque estén encendidas. */
const PLAZO_ESTADO_MS = 10_000;

/** Los que caben en el CSV (`MAX_CONTRATOS` de `services/investigador/exportar.py`). */
export const TOPE_CSV = 10_000;

/** Todos los contratos de la ficha, no solo los cargados: los compone la API. */
export async function descargarCsv(ficha: Ficha) {
  const [blob, { descargarBlob }] = await Promise.all([
    fetchBlobWithAuth("/api/v1/investigador/exportar", { method: "POST", body: JSON.stringify(compactar(ficha)) }),
    import("@/lib/export"),
  ]);
  descargarBlob(`investigador_contratos_${Date.now()}.csv`, blob, "investigador");
}

/** Con `frase`, la lee la IA; con `ficha` y sin `frase`, no. */
export interface PeticionPregunta {
  frase?: string;
  anteriores?: string[];
  ficha?: Ficha;
}

/** Hasta saberlo no se busca nada; si no se puede saber, se busca como siempre. */
export function usePreguntasActivas(): { lista: boolean; activas: boolean; esperar: () => Promise<boolean> } {
  const { data, isPending, refetch } = useQuery({
    queryKey: investigadorKeys.preguntasActivas,
    // El tope sustituye a la señal de cancelar: colgada, esta petición bloquearía la búsqueda entera.
    queryFn: () => apiGet("/api/v1/investigador/preguntar", { signal: AbortSignal.timeout(PLAZO_ESTADO_MS) }),
    staleTime: 5 * 60_000,
    retry: false,
    meta: META_ERROR_EN_LINEA,
  });
  return {
    lista: !isPending,
    activas: data?.activo === true,
    // Se suma a la petición en camino, no lanza otra.
    esperar: async () => (await refetch({ cancelRefetch: false })).data?.activo === true,
  };
}

export function usePregunta(peticion: PeticionPregunta | null) {
  const consulta = useInfiniteQuery({
    queryKey: investigadorKeys.pregunta(peticion),
    queryFn: async ({ pageParam, signal }) => {
      const data = await fetchWithAuth<Respuesta>("/api/v1/investigador/preguntar", {
        method: "POST",
        body: JSON.stringify({ ...(pageParam ?? peticion), limite: TANDA }),
        signal,
      });
      // Corregir la ficha o pedir más no es otra búsqueda. La frase no viaja. Lo que cae a
      // palabras lo cuenta la búsqueda por palabras.
      if (!pageParam && peticion?.frase && data.salida !== "palabras") {
        const hay = data.total || data.total_dudosos || data.ranking?.length || data.cifras?.some((c) => c.contratos);
        registrarEvento("busqueda_realizada", { superficie: "investigador", con_resultados: hay ? "si" : "no" });
      }
      return data;
    },
    initialPageParam: null as { ficha: Ficha; desde: number } | null,
    getNextPageParam: (ultima, tandas) => {
      const vistos = tandas.reduce((n, t) => n + (t.contratos?.length ?? 0), 0);
      return ultima.ficha && ultima.contratos?.length && vistos < ultima.total
        ? { ficha: compactar(ultima.ficha), desde: vistos }
        : null;
    },
    // Al corregir, lo que había sigue a la vista; una frase nueva es otra respuesta.
    placeholderData: peticion?.frase ? undefined : keepPreviousData,
    enabled: peticion !== null,
    // Ni volver a la pantalla ni a la pestaña puede costar otra lectura de la IA; si no la hubo, se reintenta.
    staleTime: ({ state }) => (peticion?.frase && state.data?.pages[0]?.salida !== "palabras" ? Infinity : 5 * 60_000),
    gcTime: 15 * 60_000,
    refetchOnWindowFocus: false,
    retry: false,
    meta: META_ERROR_EN_LINEA,
  });
  const tandas = consulta.data?.pages;
  return {
    ...consulta,
    // La primera tanda trae los dudosos, los avisos y lo que se entendió.
    respuesta: tandas?.[0] ?? null,
    contratos: tandas?.flatMap((t): Contrato[] => t.contratos ?? []) ?? [],
  };
}
