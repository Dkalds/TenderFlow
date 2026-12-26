/**
 * Ajustes — cuenta, sesiones, clientes conectados, claves de API (las propias y
 * las de la organización) y preferencias de notificación (C7.5).
 *
 * Nacieron como el cliente de tres superficies que C2 expuso en el backend y que
 * **no consumía nadie**: las sesiones, el tier de las claves y las preferencias.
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

export type { CreatedKey, NotificationPreference, RotatedKey };
export type MiClave = NonNullable<MyApiKeysResult["items"]>[number];
export type ClaveDeOrganizacion = NonNullable<OrganizationApiKeysResult["items"]>[number];

export const ajustesKeys = {
  cuenta: ["ajustes", "cuenta"] as const,
  sesiones: ["ajustes", "sesiones"] as const,
  clientes: ["ajustes", "clientes"] as const,
  claves: ["ajustes", "claves"] as const,
  clavesDeOrganizacion: (organizationId: number) => ["ajustes", "claves", "organizacion", organizationId] as const,
  notificaciones: ["ajustes", "notificaciones"] as const,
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

export function useCambiarNombre() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (cuerpo: Schemas["MyAccountUpdate"]) => apiMutate<MyAccount>("PATCH", "/api/v1/me/account", cuerpo),
    onSuccess: (cuenta) => {
      queryClient.setQueryData(ajustesKeys.cuenta, cuenta);
      toast.success("Nombre guardado");
      // El nombre sale también en la lista de miembros de cada organización.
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

/** Los clientes MCP (Claude, un IDE…) que consultan TenderFlow en tu nombre. */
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
    mutationFn: (input: CrearClaveInput) =>
      apiMutate("POST", "/api/v1/me/keys", input) as Promise<CreatedKey>,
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
      toast.success("Clave revocada");
      void queryClient.invalidateQueries({ queryKey: ajustesKeys.claves });
    },
    meta: META_ERROR_EN_LINEA,
  });
}

/** Las claves del equipo, también las revocadas. Solo para propietario y administrador. */
export function useClavesDeOrganizacion(organizationId: number) {
  return useQuery({
    queryKey: ajustesKeys.clavesDeOrganizacion(organizationId),
    queryFn: () =>
      fetchWithAuth<OrganizationApiKeysResult>(`/api/v1/organizations/${organizationId}/api-keys`),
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
    queryFn: () =>
      apiGet("/api/v1/me/notification-preferences") as Promise<NotificationPreferencesResult>,
    meta: META_ERROR_EN_LINEA,
  });
}

const mismoAjuste = (a: NotificationPreference, b: NotificationPreference) =>
  a.tipo === b.tipo && a.canal === b.canal && (a.organization_id ?? null) === (b.organization_id ?? null);

/**
 * Guarda las preferencias tocadas. El control cambia al pulsarlo y no al volver
 * la respuesta: son interruptores, y con la lista entera bloqueada en cada
 * cambio no se podían apagar tres avisos seguidos. Si falla, vuelve atrás.
 */
export function useGuardarPreferencias() {
  const queryClient = useQueryClient();
  const queryKey = ajustesKeys.notificaciones;
  return useMutation({
    mutationKey: queryKey,
    mutationFn: (items: NotificationPreference[]) =>
      apiMutate("PUT", "/api/v1/me/notification-preferences", items),
    onMutate: async (items) => {
      await queryClient.cancelQueries({ queryKey });
      const antes = queryClient.getQueryData<NotificationPreferencesResult>(queryKey);
      if (antes) {
        const intactas = (antes.items ?? []).filter((p) => !items.some((nueva) => mismoAjuste(p, nueva)));
        queryClient.setQueryData(queryKey, { ...antes, items: [...intactas, ...items] });
      }
      return { antes };
    },
    onError: (_error, _items, contexto) => {
      if (contexto?.antes) queryClient.setQueryData(queryKey, contexto.antes);
    },
    onSettled: () => {
      // Solo la última de varias seguidas: releer a media tanda devolvería el
      // valor viejo de las que aún no se han guardado.
      if (queryClient.isMutating({ mutationKey: queryKey }) === 1) {
        void queryClient.invalidateQueries({ queryKey });
      }
    },
    meta: { errorTitle: "No se pudieron guardar las preferencias" },
  });
}
