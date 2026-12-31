"use client";

import { sinExtraer, useTenderFactSheet } from "@/hooks/use-tender-fact-sheet";

/**
 * Lo extraído del pliego y la frase que explica por qué falta un apartado. «Sin
 * datos del anuncio» y no «el anuncio no lo publica»: puede que la ingesta
 * todavía no lo haya leído.
 *
 * `ficha` lleva de qué expediente es: en una republicación, el original.
 * `isPending` y no `isLoading`: sin conexión la consulta queda en pausa, sin
 * datos ni error, y tampoco entonces se sabe qué falta. `caida` es que no se
 * pudo preguntar; un 404 no lo es, es que nadie lo ha extraído todavía.
 */
export function useLecturaDelPliego(licitacionId: string) {
  const { data: ficha, isPending, error, refetch } = useTenderFactSheet(licitacionId);
  // `needs_review` ya no llega de la API (ADR-046); sigue en su contrato.
  const leida = ficha?.status === "extracted" || ficha?.status === "needs_review";
  const hechos = leida ? (ficha.facts ?? null) : null;
  const caida = error != null && !sinExtraer(error);
  let falta = "Sin datos del anuncio, y el pliego aún no se ha leído.";
  if (hechos) {
    falta = "Sin datos del anuncio. No localizado con certeza en el pliego.";
  } else if (ficha?.status === "failed") {
    falta = "Sin datos del anuncio. La última lectura del pliego falló.";
  } else if (caida) {
    falta = "Sin datos del anuncio. No se pudo consultar lo extraído del pliego.";
  }
  return { ficha, hechos, isPending, caida, falta, reintentar: refetch, origen: "Extraído del pliego" };
}
