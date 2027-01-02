/**
 * Los ajustes de la persona en Mi perfil: cuenta, sesiones, clientes conectados,
 * claves de API (las propias y las de la organización) y preferencias de
 * notificación.
 *
 * Todos los tipos salen del esquema generado: un campo que la API deja de
 * enviar deja de compilar aquí en vez de aparecer vacío en pantalla.
 */
"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "@/lib/toast";
import { apiGet, apiMutate, fetchWithAuth } from "@/lib/api-client";
import type {
  CreatedKey,
  McpClientsResult,
  MyAccount,
  MyApiKeysResult,
  NotificationPreference,
  NotificationPreferencesResult,
  OrganizationApiKeyCreate,
  OrganizationApiKeysResult,
  RotatedKey,
  Schemas,
  SessionsResult,
} from "@/lib/api-types";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { perfilKeys } from "@/lib/query-keys";

export type { NotificationPreference };
export type MiClave = NonNullable<MyApiKeysResult["items"]>[number];
export type ClaveDeOrganizacion = NonNullable<OrganizationApiKeysResult["items"]>[number];

export const ajustesKeys = {
  cuenta: ["ajustes", "cuenta"] as const,
  sesiones: ["ajustes", "sesiones"] as const,
  clientes: ["ajustes", "clientes"] as const,
  claves: ["ajustes", "claves"] as const,
  clavesDeOrganizacion: (organizationId: number) => ["ajustes", "claves", "organizacion", organizationId] as const,
  notificaciones: ["ajustes", "notificaciones"] as const,
  dispositivo: ["ajustes", "dispositivo"] as const,
  pushAlDia: ["ajustes", "push-al-dia"] as const,
};

// ── Cuenta ──────────────────────────────────────────────────────────────────

/** Nombre, correo y formas de entrar. `/auth/me` no dice lo último. */
export function useMiCuenta() {
  return useQuery({
    queryKey: ajustesKeys.cuenta,
    queryFn: () => apiGet("/api/v1/me/account") as Promise<MyAccount>,
    meta: META_ERROR_EN_LINEA,
  });
}

/** Nombre y cargo: los dos los ve el equipo. */
export function useGuardarMisDatos() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (cuerpo: Schemas["MyAccountUpdate"]) => apiMutate<MyAccount>("PATCH", "/api/v1/me/account", cuerpo),
    onSuccess: (cuenta) => {
      queryClient.setQueryData(ajustesKeys.cuenta, cuenta);
      toast.success("Guardado. Así te ve ya tu equipo.");
      // Los dos salen también en la lista de miembros de cada organización.
      void queryClient.invalidateQueries({ queryKey: ["organization-members"] });
    },
    meta: META_ERROR_EN_LINEA,
  });
}

// ── Sesiones (C2.1) y clientes conectados ───────────────────────────────────

export function useSesiones() {
  return useQuery({
    queryKey: ajustesKeys.sesiones,
    queryFn: () => apiGet("/api/v1/me/sessions") as Promise<SessionsResult>,
    // Corta: la lista es sobre todo para revocar lo que no reconoces, y una
    // sesión que ya cerraste y sigue apareciendo es exactamente la duda que
    // esta pantalla viene a resolver.
    staleTime: 15_000,
    meta: META_ERROR_EN_LINEA,
  });
}

export function useRevocarSesion() {
  const queryClient = useQueryClient();
  return useMutation({
    // `id` es texto: el backend identifica la sesión por su hash, no por un
    // autoincremental — mandar el token crudo por la URL lo dejaría en los logs
    // del proxy y en el historial del navegador.
    mutationFn: (id: string) => apiMutate("DELETE", `/api/v1/me/sessions/${id}`),
    onSuccess: () => {
      toast.success("Sesión cerrada");
      void queryClient.invalidateQueries({ queryKey: ajustesKeys.sesiones });
    },
    // En línea: la causa más normal es la sesión antigua, y su arreglo —volver
    // a entrar— es un botón, no un toast.
    meta: META_ERROR_EN_LINEA,
  });
}

/** Cierra todas las sesiones menos esta. */
export function useCerrarOtrasSesiones() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => apiMutate<Schemas["SessionsRevoked"]>("DELETE", "/api/v1/me/sessions"),
    onSuccess: ({ sessions_revoked: cerradas }) => {
      toast.success(cerradas === 1 ? "Se ha cerrado 1 sesión" : `Se han cerrado ${cerradas} sesiones`);
      void queryClient.invalidateQueries({ queryKey: ajustesKeys.sesiones });
    },
    meta: META_ERROR_EN_LINEA,
  });
}

/** Los clientes MCP (Claude, un IDE…) que consultan Outvey en tu nombre. */
export function useClientesConectados() {
  return useQuery({
    queryKey: ajustesKeys.clientes,
    queryFn: () => apiGet("/api/v1/me/mcp-clients") as Promise<McpClientsResult>,
    meta: META_ERROR_EN_LINEA,
  });
}

export function useDesconectarCliente() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => apiMutate<void>("DELETE", `/api/v1/me/mcp-clients/${encodeURIComponent(id)}`),
    onSuccess: () => {
      toast.success("Aplicación desconectada");
      void queryClient.invalidateQueries({ queryKey: ajustesKeys.clientes });
    },
    meta: META_ERROR_EN_LINEA,
  });
}

// ── Claves de API (C2.3) ────────────────────────────────────────────────────

export function useClaves() {
  return useQuery({
    queryKey: ajustesKeys.claves,
    queryFn: () => apiGet("/api/v1/me/keys") as Promise<MyApiKeysResult>,
    meta: META_ERROR_EN_LINEA,
  });
}

/**
 * Cuerpo de `POST /me/keys`, del contrato. Se escribía a mano con `scopes`
 * como lista y `ttl_days`, cuando la API recibe una cadena separada por comas
 * y `expires_days`: nadie los mandaba y por eso no fallaba.
 */
export type CrearClaveInput = import("@/lib/api-types").Schemas["CreateKeyBody"];

export function useCrearClave() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: CrearClaveInput) => apiMutate("POST", "/api/v1/me/keys", input) as Promise<CreatedKey>,
    onSuccess: () => {
      // Sin toast de éxito: el secreto se enseña en un aviso que **no**
      // desaparece solo, porque no hay endpoint que lo vuelva a exponer. Un
      // toast efímero para un valor irrecuperable sería una trampa — el mismo
      // criterio que la pantalla de webhooks.
      void queryClient.invalidateQueries({ queryKey: ajustesKeys.claves });
    },
    // El fallo se pinta junto al formulario, con su arreglo cuando lo tiene
    // (la sesión antigua pide volver a entrar). Antes salía un toast propio
    // —«No se pudo crear la clave», sin motivo— y encima el global.
    meta: META_ERROR_EN_LINEA,
  });
}

export interface RotarClaveInput {
  keyId: number;
  /** Días que la clave anterior sigue valiendo; 0 la apaga ya. */
  diasDeGracia: number;
}

/**
 * Rota una clave: la API acuña otra con los mismos permisos y deja la anterior
 * viva `diasDeGracia` días, para migrar la integración sin cortes. Como al
 * crearla, el token nuevo viaja una sola vez.
 *
 * Con `organizationId`, la clave es de la organización (y también al revocar).
 * `ajustesKeys.claves` es prefijo de las suyas: una invalidación sirve a las dos.
 */
export function useRotarClave(organizationId?: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ keyId, diasDeGracia }: RotarClaveInput) =>
      apiMutate<RotatedKey>(
        "POST",
        organizationId == null
          ? `/api/v1/me/keys/rotate?key_id=${keyId}&grace_days=${diasDeGracia}`
          : `/api/v1/organizations/${organizationId}/api-keys/${keyId}/rotate?grace_days=${diasDeGracia}`,
      ),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ajustesKeys.claves }),
    meta: META_ERROR_EN_LINEA,
  });
}

/** Revoca una clave al momento: lo que la use deja de entrar. */
export function useRevocarClave(organizationId?: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (keyId: number) =>
      apiMutate<void>(
        "DELETE",
        organizationId == null
          ? `/api/v1/me/keys/${keyId}`
          : `/api/v1/organizations/${organizationId}/api-keys/${keyId}`,
      ),
    onSuccess: () => {
      toast.success("Clave retirada");
      void queryClient.invalidateQueries({ queryKey: ajustesKeys.claves });
    },
    meta: META_ERROR_EN_LINEA,
  });
}

/** Las claves del equipo, también las revocadas. Solo para propietario y administrador. */
export function useClavesDeOrganizacion(organizationId: number) {
  return useQuery({
    queryKey: ajustesKeys.clavesDeOrganizacion(organizationId),
    queryFn: () => fetchWithAuth<OrganizationApiKeysResult>(`/api/v1/organizations/${organizationId}/api-keys`),
    meta: META_ERROR_EN_LINEA,
  });
}

export function useCrearClaveDeOrganizacion(organizationId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: OrganizationApiKeyCreate) =>
      apiMutate<CreatedKey>("POST", `/api/v1/organizations/${organizationId}/api-keys`, input),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ajustesKeys.clavesDeOrganizacion(organizationId) }),
    meta: META_ERROR_EN_LINEA,
  });
}

// ── Preferencias de notificación (C2.7) ─────────────────────────────────────

export function usePreferencias() {
  return useQuery({
    queryKey: ajustesKeys.notificaciones,
    queryFn: () => apiGet("/api/v1/me/notification-preferences") as Promise<NotificationPreferencesResult>,
    meta: META_ERROR_EN_LINEA,
  });
}

const mismoAjuste = (a: NotificationPreference, b: NotificationPreference) =>
  a.tipo === b.tipo && a.canal === b.canal && (a.organization_id ?? null) === (b.organization_id ?? null);

/**
 * Guarda un ajuste de avisos. El control cambia al pulsarlo y no al volver la
 * respuesta: con la lista entera bloqueada en cada cambio no se podían apagar
 * tres avisos seguidos. Si falla, vuelve atrás.
 */
function useGuardarAjusteDeAvisos<T>(
  enviar: (cambio: T) => Promise<unknown>,
  aplicar: (antes: NotificationPreferencesResult, cambio: T) => NotificationPreferencesResult,
) {
  const queryClient = useQueryClient();
  const queryKey = ajustesKeys.notificaciones;
  return useMutation({
    mutationKey: queryKey,
    // En fila: la entrega viaja entera, y dos a la vez podrían llegar al revés.
    scope: { id: "ajustes-de-avisos" },
    mutationFn: enviar,
    onMutate: async (cambio) => {
      await queryClient.cancelQueries({ queryKey });
      const antes = queryClient.getQueryData<NotificationPreferencesResult>(queryKey);
      if (antes) queryClient.setQueryData(queryKey, aplicar(antes, cambio));
      return { antes };
    },
    onError: (_error, _cambio, contexto) => {
      if (contexto?.antes) queryClient.setQueryData(queryKey, contexto.antes);
    },
    onSettled: () => {
      // Solo la última de varias seguidas: releer a media tanda devolvería el
      // valor viejo de las que aún no se han guardado.
      if (queryClient.isMutating({ mutationKey: queryKey }) === 1) {
        void queryClient.invalidateQueries({ queryKey });
        void queryClient.invalidateQueries({ queryKey: perfilKeys.repasos });
      }
    },
    meta: { errorTitle: "No se pudieron guardar las preferencias" },
  });
}

export function useGuardarPreferencias() {
  return useGuardarAjusteDeAvisos(
    (items: NotificationPreference[]) => apiMutate("PUT", "/api/v1/me/notification-preferences", items),
    (antes, items) => ({
      ...antes,
      items: [...(antes.items ?? []).filter((p) => !items.some((nueva) => mismoAjuste(p, nueva))), ...items],
    }),
  );
}

/** La pausa, el relevo y el resumen por correo: viajan siempre los cuatro. */
export function useGuardarEntrega() {
  return useGuardarAjusteDeAvisos(
    (entrega: Schemas["EntregaDeAvisosUpdate"]) =>
      apiMutate("PUT", "/api/v1/me/notification-preferences/entrega", entrega),
    (antes, entrega) => ({ ...antes, entrega }),
  );
}
