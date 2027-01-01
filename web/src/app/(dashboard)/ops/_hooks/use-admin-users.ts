"use client";

/**
 * Usuarios de la instancia: la lista y las decisiones sobre cada uno —quién es
 * administrador, quién conserva el acceso y a quién se le borran los datos.
 *
 * La lista se pide **con los desactivados**. Sin ellos la columna «Estado» no
 * podía decir otra cosa que «Activo», y a quien se daba de baja desaparecía de
 * la única pantalla desde la que se le podía devolver el acceso.
 *
 * El 403 de la guarda de admin viene en inglés («Admin required.»). El panel
 * pinta el fallo con `PanelError` (mensaje humano por estado y el `detail`
 * plegado en «Detalle técnico»), así que el 403 —y solo el 403— se reescribe a
 * castellano para que tampoco el detalle lo diga en inglés.
 */

import { useMemo } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "@/lib/toast";
import { ApiError, apiGet, apiMutate } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { adminKeys } from "@/lib/query-keys";
import { META_SESION_RECIENTE } from "@/lib/reautenticacion";

type AdminUserOut = Schemas["AdminUserOut"];

export interface UserRow {
  id: number;
  email: string;
  display_name: string;
  is_admin: boolean;
  active: boolean;
  last_login: string | null;
  created_at: string | null;
  oauth_provider: string | null;
  /** Sus datos personales ya se borraron: no queda correo ni nombre. */
  anonimizada: boolean;
  /** Por qué no se le escribe: su dirección rebotó o marcó un correo como no deseado. */
  correo_suspendido: "rebote" | "queja" | null;
}

/** El máximo que sirve `GET /admin/users` (`MAX_PAGE_LIMIT`). */
export const LIMITE_USUARIOS = 500;

/** Lo que la API entiende en `POST /admin/users/{id}/deactivate`. */
export type AccionAcceso = "deactivate" | "reactivate" | "anonymize" | "restore_email";

const HECHO: Record<AccionAcceso, string> = {
  deactivate: "Usuario desactivado: sus sesiones y sus claves de API quedan revocadas",
  reactivate: "Usuario reactivado",
  anonymize: "Cuenta anonimizada: sus datos personales se han borrado",
  restore_email: "Se le vuelve a escribir. Sus avisos los reactiva esa persona desde Mi Watchlist",
};

async function cargarUsuarios(): Promise<AdminUserOut[]> {
  try {
    return await apiGet("/api/v1/admin/users", {
      params: { query: { include_deactivated: true, limit: LIMITE_USUARIOS } },
    });
  } catch (error) {
    if (error instanceof ApiError && error.status === 403) {
      throw new ApiError(403, "Hace falta ser administrador");
    }
    throw error;
  }
}

export function useAdminUsers() {
  const queryClient = useQueryClient();

  const {
    data: usersData,
    isLoading,
    error,
    refetch,
  } = useQuery<AdminUserOut[]>({
    queryKey: adminKeys.users,
    queryFn: cargarUsuarios,
    // El fallo se pinta en el panel: sin toast encima.
    meta: META_ERROR_EN_LINEA,
  });

  const users = useMemo<UserRow[]>(
    () =>
      (usersData ?? []).map((u) => ({
        id: u.id,
        email: u.email ?? "",
        display_name: u.display_name ?? "",
        is_admin: !!u.is_admin,
        active: !u.deactivated_at,
        last_login: u.ultimo_uso ?? null,
        created_at: u.created_at ?? null,
        oauth_provider: u.oauth_provider ?? null,
        anonimizada: !!u.deactivated_at && !u.email,
        correo_suspendido: u.correo_suspendido ?? null,
      })),
    [usersData],
  );

  const alTerminar = () => {
    void queryClient.invalidateQueries({ queryKey: adminKeys.users });
    void queryClient.invalidateQueries({ queryKey: adminKeys.auditoria });
  };

  const toggleAdmin = useMutation({
    mutationFn: (vars: { id: number; is_admin: boolean }) =>
      apiMutate("PUT", `/api/v1/admin/users/${vars.id}/admin`, {
        is_admin: vars.is_admin,
      }),
    onSuccess: (_data, vars) => {
      alTerminar();
      toast.success(vars.is_admin ? "Ya es administrador" : "Ya no es administrador");
    },
    // El motivo real viaja en el `detail` de la API, que el aviso global pone
    // de descripción; antes el toast preguntaba «¿Tienes permisos de
    // administrador?» a quien acababa de usarlos.
    meta: { ...META_SESION_RECIENTE, errorTitle: "No se pudo cambiar el rol" },
  });

  const cambiarAcceso = useMutation({
    mutationFn: (vars: { id: number; action: AccionAcceso }) =>
      apiMutate("POST", `/api/v1/admin/users/${vars.id}/deactivate`, { action: vars.action }),
    onSuccess: (_data, vars) => {
      alTerminar();
      // La fila de un invitado dice si su cuenta está desactivada.
      void queryClient.invalidateQueries({ queryKey: adminKeys.invitadosSinAcceso });
      toast.success(HECHO[vars.action]);
    },
    meta: { ...META_SESION_RECIENTE, errorTitle: "No se pudo cambiar el acceso" },
  });

  return { users, isLoading, error, refetch: () => void refetch(), toggleAdmin, cambiarAcceso };
}
