"use client";

/** Activar, probar y quitar los avisos push de este dispositivo. */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ajustesKeys, usePreferencias } from "@/hooks/use-ajustes";
import { apiMutate } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { useSession } from "@/lib/auth";
import { estadoPush, quienActivoPush, quitarPush, recordarPush, suscribirPush } from "@/lib/avisos-push";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";

const RUTA = "/api/v1/me/notification-preferences/push";

async function activar(clavePublica: string, persona: string) {
  await apiMutate<void>("PUT", RUTA, await suscribirPush(clavePublica));
  recordarPush(persona);
}

export function useEstadoPush() {
  const persona = useSession().user?.user_id;
  return useQuery({
    queryKey: [...ajustesKeys.dispositivo, persona],
    queryFn: () => estadoPush(String(persona)),
    enabled: persona !== undefined,
    // Se lee del navegador, también sin red, y cambia fuera de aquí: en sus ajustes.
    networkMode: "always",
    staleTime: 0,
    refetchOnWindowFocus: "always",
    meta: META_ERROR_EN_LINEA,
  });
}

function useCambiarPush<T, R>(cambiar: (valor: T) => Promise<R>) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: cambiar,
    onSettled: () => queryClient.invalidateQueries({ queryKey: ajustesKeys.dispositivo }),
    meta: META_ERROR_EN_LINEA,
  });
}

/** El permiso llega ya pedido: Safari solo lo enseña si se pide en el propio clic. */
export function useActivarPush(clavePublica: string) {
  const persona = useSession().user?.user_id;
  return useCambiarPush(async (permiso: Promise<NotificationPermission>) => {
    if ((await permiso) === "granted") await activar(clavePublica, String(persona));
  });
}

export function useDesactivarPush() {
  // A la vez: con que una de las dos funcione, dejan de llegar.
  return useCambiarPush<void, unknown>(() => Promise.all([quitarPush(), apiMutate<void>("DELETE", RUTA)]));
}

export function useProbarPush() {
  return useCambiarPush<void, Schemas["PruebaDePush"]>(() => apiMutate("POST", `${RUTA}/prueba`));
}

/**
 * Deja el dispositivo con la sesión y la clave de hoy: al volver a entrar la sesión es
 * otra, y el navegador puede haber cambiado de dirección por su cuenta. Si quien entra no
 * es quien los activó, los quita.
 */
export function usePushAlDia() {
  const clavePublica = usePreferencias().data?.push_clave_publica;
  const persona = useSession().user?.user_id;
  const queryClient = useQueryClient();
  // Consulta y no efecto: lo montan el menú del rail y el de móvil, y va una vez por carga.
  useQuery({
    queryKey: [...ajustesKeys.pushAlDia, persona, clavePublica],
    queryFn: async () => {
      if (Notification.permission === "granted") {
        await (quienActivoPush() === String(persona) ? activar(String(clavePublica), String(persona)) : quitarPush());
        await queryClient.invalidateQueries({ queryKey: ajustesKeys.dispositivo });
      }
      return null;
    },
    enabled: Boolean(clavePublica) && persona !== undefined,
    staleTime: Infinity,
    meta: META_ERROR_EN_LINEA,
  });
}
