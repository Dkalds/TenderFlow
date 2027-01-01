"use client";

import { useMutation } from "@tanstack/react-query";
import { apiMutate } from "@/lib/api-client";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";

/** Qué se deja de recibir, con los datos firmados del enlace del correo. */
export type EnlaceDeBaja =
  { de: "alertas"; datos: { k: string; t: string } } | { de: "tipo"; datos: { u: string; tipo: string; t: string } };

const RUTA: Record<EnlaceDeBaja["de"], string> = {
  alertas: "/api/v1/watchlist/rules/baja",
  tipo: "/api/v1/notifications/baja",
};

/** Hace la baja del enlace. No pide sesión: la autoriza su firma. Los fallos se cuentan en la página. */
export function useBajaCorreo() {
  return useMutation({
    mutationFn: ({ de, datos }: EnlaceDeBaja) => apiMutate("POST", `${RUTA[de]}?${new URLSearchParams(datos)}`),
    meta: META_ERROR_EN_LINEA,
  });
}
