"use client";

/**
 * Diccionario de tecnologías (`/tecnologias/keywords`): las palabras que
 * deciden qué expedientes entran en el producto y con qué tecnología.
 *
 * Cada escritura devuelve o invalida el diccionario entero, así que la tarjeta
 * siempre pinta lo que quedó guardado y no lo que creía haber cambiado.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiGet, apiMutate } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { adminKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";

const RUTA = "/api/v1/tecnologias/keywords";

export type Diccionario = Schemas["DiccionarioOut"];

export interface Termino {
  tecnologia: string;
  keyword: string;
}

export function useDiccionario() {
  return useQuery<Diccionario>({
    queryKey: adminKeys.diccionario,
    queryFn: () => apiGet(RUTA) as Promise<Diccionario>,
    meta: META_ERROR_EN_LINEA,
  });
}

/**
 * En cuántos expedientes ya guardados sin tecnología aparece una palabra. Es una
 * lectura, pero se pide con un botón y para una palabra concreta: nada que cachear.
 */
export function useImpactoTermino() {
  return useMutation({
    mutationFn: (keyword: string) =>
      apiGet(`${RUTA}/impacto`, { params: { query: { keyword } } }) as Promise<Schemas["ImpactoOut"]>,
    meta: { errorTitle: "No se pudo medir el impacto" },
  });
}

export function useAnadirTermino() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (termino: Termino) => apiMutate<Diccionario>("PUT", RUTA, termino),
    onSuccess: (diccionario, { keyword }) => {
      queryClient.setQueryData(adminKeys.diccionario, diccionario);
      toast.success(`«${keyword}» añadida: vale para lo que entre desde ahora`);
    },
    meta: { errorTitle: "No se pudo añadir la palabra" },
  });
}

export function useRetirarTermino() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ tecnologia, keyword }: Termino) =>
      apiMutate<Diccionario>("DELETE", `${RUTA}?${new URLSearchParams({ tecnologia, keyword })}`),
    onSuccess: (diccionario, { keyword }) => {
      queryClient.setQueryData(adminKeys.diccionario, diccionario);
      toast.success(`«${keyword}» retirada: lo ya clasificado no cambia`);
    },
    meta: { errorTitle: "No se pudo retirar la palabra" },
  });
}

/** Copia a la lista editable las palabras de serie que falten; no recupera las retiradas. */
export function useSembrarDiccionario() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => apiMutate<Schemas["StatusOk"]>("POST", `${RUTA}/sembrar`),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: adminKeys.diccionario });
      // La API no dice cuántas faltaban: puede que ninguna.
      toast.success("Lista de serie revisada");
    },
    meta: { errorTitle: "No se pudieron añadir las palabras de serie" },
  });
}
