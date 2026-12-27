"use client";

import { useMutation } from "@tanstack/react-query";
import type { components } from "@/generated/api";
import { apiMutate } from "@/lib/api-client";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";

/**
 * Canjea el token del enlace del correo y fija la contraseña con la que se va a
 * entrar (`POST /auth/verify-email`). Con 200 la API deja la cookie de sesión.
 * Sin aviso global: cada fallo tiene su sitio en `verificacion-correo.tsx`.
 */
export function useVerificarCorreo() {
  return useMutation({
    mutationFn: (cuerpo: components["schemas"]["EmailVerificationConfirm"]) =>
      apiMutate("POST", "/api/v1/auth/verify-email", cuerpo),
    meta: META_ERROR_EN_LINEA,
  });
}
