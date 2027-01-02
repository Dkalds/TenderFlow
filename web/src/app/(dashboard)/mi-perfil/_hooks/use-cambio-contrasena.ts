/**
 * Cambiar la contraseña desde Mi perfil › Mi cuenta (`POST /auth/password/change`).
 *
 * El fallo va en línea (`META_ERROR_EN_LINEA`): «la contraseña actual no es
 * correcta» se lee en su campo y el resto junto al formulario, y un toast encima
 * lo diría dos veces.
 *
 * El cambio cierra las demás sesiones y desactiva las claves de API de la
 * cuenta, así que sus dos listas se refrescan: si no, la pantalla seguiría
 * enseñando como vivas unas claves que ya no abren nada.
 */
"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "@/lib/toast";
import { ajustesKeys } from "@/hooks/use-ajustes";
import { ApiError, apiMutate } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";

export type CambioContrasena = Schemas["PasswordChangeRequest"];

/** `type` del 400 por la contraseña actual (`ContrasenaActualErronea` en `api/errors.py`). */
export const TIPO_ACTUAL_ERRONEA = "https://licitaciones-sap/errors/wrong-current-password";

/** ¿Falla la actual, y no la nueva ni el servidor? */
export const fallaLaActual = (error: unknown): error is ApiError =>
  error instanceof ApiError && error.tipo === TIPO_ACTUAL_ERRONEA;

/** El enlace para estrenar contraseña de quien solo entra con un proveedor. */
export function usePedirPrimeraContrasena() {
  return useMutation({
    mutationFn: () => apiMutate<Schemas["DetailMessage"]>("POST", "/api/v1/auth/password/first"),
    meta: META_ERROR_EN_LINEA,
  });
}

export function useCambiarContrasena() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (cuerpo: CambioContrasena) =>
      apiMutate<Schemas["StatusOk"]>("POST", "/api/v1/auth/password/change", cuerpo),
    onSuccess: () => {
      toast.success("Contraseña cambiada");
      void queryClient.invalidateQueries({ queryKey: ajustesKeys.sesiones });
      void queryClient.invalidateQueries({ queryKey: ajustesKeys.claves });
      void queryClient.invalidateQueries({ queryKey: ajustesKeys.clientes });
    },
    meta: META_ERROR_EN_LINEA,
  });
}
