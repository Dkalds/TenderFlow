"use client";

/**
 * La petición de las empresas vigiladas y sus movimientos.
 *
 * Sus ids marcan esas empresas en el mapa y en la tabla, y sus señales son las
 * «Novedades de 30 días» del resumen.
 *
 * No depende del ámbito global a propósito: la watchlist es el ámbito, y una
 * señal «entra en Galicia» no puede desaparecer porque la barra filtre por
 * Madrid.
 */

import { useQuery } from "@tanstack/react-query";

import { apiGet } from "@/lib/api-client";
import { competitiveKeys } from "@/lib/query-keys";

import type { Movimientos } from "./vigilados";

/** Ventana de los movimientos, en días. */
const DIAS_VIGILADOS = 30;

export function useMovimientosVigiladas() {
  return useQuery<Movimientos>({
    queryKey: competitiveKeys.watchlistMovimientos(DIAS_VIGILADOS),
    queryFn: () =>
      apiGet("/api/v1/competitive/watchlist/movimientos", {
        params: { query: { dias: DIAS_VIGILADOS } },
      }) as Promise<Movimientos>,
    staleTime: 5 * 60 * 1000,
  });
}
