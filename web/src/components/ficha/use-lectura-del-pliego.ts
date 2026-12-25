"use client";

import { useTenderFactSheet } from "@/hooks/use-tender-fact-sheet";
import { ApiError } from "@/lib/api-client";

/**
 * Lo extraído del pliego, para los apartados que el anuncio no trae, y la frase
 * que explica por qué falta uno. «Sin datos del anuncio» y no «el anuncio no lo
 * publica»: la PSCP publica criterios y solvencia que la ingesta no lee.
 */
export function useLecturaDelPliego(licitacionId: string) {
  const { data: ficha, isLoading, error } = useTenderFactSheet(licitacionId);
  const leida = ficha?.status === "extracted" || ficha?.status === "needs_review";
  const hechos = leida ? (ficha.facts ?? null) : null;
  const porRevisar = ficha?.status === "needs_review";
  let falta = "Sin datos del anuncio. Falta extraer el pliego, en la sección Pliegos.";
  if (hechos) {
    falta = porRevisar
      ? "Sin datos del anuncio ni del pliego, cuya lectura quedó incompleta."
      : "Sin datos del anuncio ni del pliego.";
  } else if (error && !(error instanceof ApiError && error.status === 404)) {
    falta = "Sin datos del anuncio. No se pudo consultar lo extraído del pliego.";
  }
  return { hechos, isLoading, falta, origen: porRevisar ? "Extraído del pliego, por revisar" : "Extraído del pliego" };
}
