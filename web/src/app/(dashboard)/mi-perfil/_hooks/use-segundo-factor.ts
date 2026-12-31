/**
 * Las cuatro llamadas del segundo factor desde Mi perfil › Mi cuenta (CU-25).
 *
 * Todas con `META_ERROR_EN_LINEA`: el fallo se pinta junto al paso que lo
 * provocó (un código equivocado, la sesión antigua), y un toast encima diría
 * lo mismo dos veces.
 *
 * Si la cuenta tiene el segundo factor activo lo dice `/auth/me`
 * (`mfa_required`), que lo calcula en cada petición: tras confirmar o quitar
 * basta con refrescar la sesión.
 */
"use client";

import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { toast } from "@/lib/toast";
import { ApiError, apiMutate } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { useSession } from "@/lib/auth";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";

export type AltaSegundoFactor = Schemas["TotpSetupResult"];
export type ConfirmacionSegundoFactor = Schemas["TotpConfirmResult"];

/**
 * El alta en curso, la empiece la frase de arriba o su fila. Pedir otro secreto
 * antes de confirmar sustituye al anterior.
 */
export function useAlta() {
  const { refresh } = useSession();
  const [uri, setUri] = useState<string | null>(null);
  const iniciar = useMutation({
    mutationFn: () => apiMutate<AltaSegundoFactor>("POST", "/api/v1/auth/totp/setup"),
    onSuccess: (alta) => setUri(alta.otpauth_uri),
    // 409: otra pestaña lo activó mientras tanto; la sesión lo sabrá.
    onError: (fallo) => {
      if (fallo instanceof ApiError && fallo.status === 409) void refresh();
    },
    meta: META_ERROR_EN_LINEA,
  });
  return {
    uri,
    empezar: () => iniciar.mutate(),
    cerrar: () => setUri(null),
    pendiente: iniciar.isPending,
    error: iniciar.error,
  };
}

export type Alta = ReturnType<typeof useAlta>;

/** Confirma el alta con el primer código; la respuesta trae los de recuperación. */
export function useConfirmarAlta() {
  const { refresh } = useSession();
  return useMutation({
    mutationFn: (code: string) => apiMutate<ConfirmacionSegundoFactor>("POST", "/api/v1/auth/totp/confirm", { code }),
    onSuccess: () => void refresh(),
    meta: META_ERROR_EN_LINEA,
  });
}

/**
 * Diez códigos de recuperación nuevos con un código vigente de la app; los
 * anteriores dejan de valer. El segundo factor sigue activo: no hay sesión que
 * refrescar.
 */
export function useRegenerarCodigos() {
  return useMutation({
    mutationFn: (code: string) =>
      apiMutate<ConfirmacionSegundoFactor>("POST", "/api/v1/auth/totp/recovery-codes", { code }),
    meta: META_ERROR_EN_LINEA,
  });
}

/** Quita el segundo factor con un código vigente o uno de recuperación. */
export function useQuitarSegundoFactor() {
  const { refresh } = useSession();
  return useMutation({
    mutationFn: (code: string) => apiMutate<unknown>("DELETE", "/api/v1/auth/totp", { code }),
    onSuccess: () => {
      toast.success("Segundo paso quitado");
      void refresh();
    },
    meta: META_ERROR_EN_LINEA,
  });
}
