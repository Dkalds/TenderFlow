"use client";

import { useActiveOrganizationId, useOrganizationMembers } from "@/hooks/use-organization";

/** A quién se le puede filtrar el tablero: los miembros activos, con el nombre que se lee. */
export function useMiembrosActivos(): { id: string; nombre: string }[] {
  return (useOrganizationMembers(useActiveOrganizationId()).data ?? [])
    .filter((miembro) => miembro.status === "active")
    .map((miembro) => ({
      id: String(miembro.user_id),
      nombre: miembro.display_name || miembro.email || `Miembro ${miembro.user_id}`,
    }));
}
