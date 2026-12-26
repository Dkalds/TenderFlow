"use client";

/** `POST /api/v1/search/semantic`, con la petición entera en la clave de caché. */

import { useQuery } from "@tanstack/react-query";
import { fetchWithAuth } from "@/lib/api-client";
import type { FiltrosCorpus } from "@/lib/api-types";
import { registrarEvento } from "@/lib/analytics";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { investigadorKeys } from "@/lib/query-keys";
import { mismaBusqueda } from "../_lib/paginas";
import type { Orden, SemanticSearchResponse } from "../_lib/types";
import type { LecturaDeFrase } from "./use-asistente";

export type PeticionBusqueda = {
  q: string;
  top_k: number;
  alpha: number;
  /** Solo si se eligió en la lista; sin él, el que diga la frase. */
  orden?: Orden;
} & LecturaDeFrase &
  FiltrosCorpus;

export function useBusqueda(
  peticion: PeticionBusqueda,
  {
    lista,
    primeraTanda,
  }: {
    /** Los ajustes guardados ya se leyeron: antes, la petición saldría con otros. */
    lista: boolean;
    /** Lo que pide una búsqueda nueva; por encima es «Mostrar más». */
    primeraTanda: number;
  },
) {
  return useQuery({
    queryKey: investigadorKeys.busqueda(peticion),
    queryFn: async ({ signal }) => {
      // `fetchWithAuth` adjunta el CSRF en las mutaciones y normaliza el error
      // a `ApiError` con el `detail` RFC-7807.
      const data = await fetchWithAuth<SemanticSearchResponse>("/api/v1/search/semantic", {
        method: "POST",
        body: JSON.stringify(peticion),
        signal,
      });
      // Boca del embudo. `con_resultados` es lo que separa uso de fricción:
      // una búsqueda que no devuelve nada no dice que el producto sirva. Va
      // aquí y no al pintar: la lista que vuelve de la caché no es otra
      // búsqueda. El término buscado NO viaja — es la estrategia comercial de
      // quien lo escribe, igual que las keywords de una regla de vigilancia.
      // Ni «Mostrar más» ni reordenar son otra búsqueda: no cuentan otra vez.
      if (peticion.top_k <= primeraTanda && !peticion.orden) {
        registrarEvento("busqueda_realizada", {
          superficie: "investigador",
          con_resultados: data.hits.length > 0 ? "si" : "no",
        });
      }
      return data;
    },
    // «Mostrar más» y el orden enseñan la lista que había mientras llega la
    // nueva; cualquier otro cambio de la petición es otra búsqueda.
    placeholderData: (previo, consultaPrevia) =>
      mismaBusqueda(consultaPrevia?.queryKey, peticion) ? previo : undefined,
    enabled: lista && peticion.q.length > 0,
    // Los anuncios no cambian de un minuto a otro: volver de una ficha
    // encuentra la lista sin esperar ni pedirla otra vez.
    staleTime: 5 * 60_000,
    gcTime: 15 * 60_000,
    retry: false,
    // El fallo se pinta en la propia pantalla, con su «Reintentar».
    meta: META_ERROR_EN_LINEA,
  });
}
