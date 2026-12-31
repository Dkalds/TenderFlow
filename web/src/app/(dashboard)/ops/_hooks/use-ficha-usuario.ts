"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiMutate, fetchWithAuth, urlApi } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { adminKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";

export type Ficha = Schemas["AdminUserDetalle"];
export type AvisoDeExpediente = Schemas["AvisoDeExpediente"];

/** Las acciones de `POST /admin/users/{id}/deactivate` que se ofrecen en la ficha. */
export type AccionDeCuenta = "send_password_link" | "revoke_sessions" | "unlock_login" | "remove_totp";

/** Lo que se dice al terminar; con dos textos, el segundo es para cuando el correo no salió. */
const HECHO: Record<AccionDeCuenta, [string, string?]> = {
  send_password_link: ["Enlace enviado: caduca en 30 minutos", "El correo con el enlace no salió"],
  revoke_sessions: ["Sesiones cerradas: tendrá que volver a entrar"],
  unlock_login: ["Bloqueo quitado: ya puede volver a probar"],
  remove_totp: [
    "Verificación en dos pasos quitada, y su titular avisado por correo",
    "Verificación en dos pasos quitada, pero el correo de aviso no salió",
  ],
};

const SI_NO_SALE: Partial<Record<AccionDeCuenta, string>> = {
  send_password_link:
    "Si su correo está suspendido, pulsa antes «Volver a escribir»; si no, revisa la configuración de correo.", // pragma: allowlist secret -- texto de pantalla
  remove_totp: "Avisa tú a esa persona por otro medio.",
};

/** La ficha de una persona. Cada lectura deja constancia en la auditoría. */
export function useFichaUsuario(userId: number) {
  return useQuery<Ficha>({
    queryKey: adminKeys.fichaUsuario(userId),
    queryFn: () => fetchWithAuth<Ficha>(urlApi("/api/v1/admin/users/{user_id}", { user_id: userId })),
    meta: META_ERROR_EN_LINEA,
  });
}

/** Qué pasó con un expediente para esa persona; no pide nada hasta que hay uno. */
export function useAvisoDeExpediente(userId: number, expediente: string) {
  return useQuery<AvisoDeExpediente>({
    queryKey: adminKeys.avisoDeExpediente(userId, expediente),
    queryFn: () =>
      fetchWithAuth<AvisoDeExpediente>(
        urlApi("/api/v1/admin/users/{user_id}/aviso", { user_id: userId }, { expediente }),
      ),
    enabled: expediente !== "",
    meta: META_ERROR_EN_LINEA,
  });
}

export function useAccionDeCuenta(userId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (action: AccionDeCuenta) =>
      apiMutate<Schemas["AdminUserAction"]>("POST", `/api/v1/admin/users/${userId}/deactivate`, { action }),
    onSuccess: (respuesta, action) => {
      void queryClient.invalidateQueries({ queryKey: adminKeys.users });
      void queryClient.invalidateQueries({ queryKey: adminKeys.auditoria });
      const [hecho, sinCorreo] = HECHO[action];
      if (respuesta.correo_enviado === false) {
        toast.warning(sinCorreo ?? hecho, { description: SI_NO_SALE[action] });
      } else {
        toast.success(hecho);
      }
    },
    // El fallo se pinta junto a la acción, con «Volver a entrar» si es lo que pide.
    meta: META_ERROR_EN_LINEA,
  });
}
