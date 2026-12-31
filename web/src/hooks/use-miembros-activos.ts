"use client";

import { useActiveOrganizationId, useOrganizationMembers } from "@/hooks/use-organization";

/** Los miembros activos de la organización, con el nombre que se lee. */
export function useMiembrosActivos(): { id: string; nombre: string }[] {
  return (useOrganizationMembers(useActiveOrganizationId()).data ?? [])
    .filter((miembro) => miembro.status === "active")
    .map((miembro) => ({
      id: String(miembro.user_id),
      nombre: miembro.display_name || miembro.email || `Miembro ${miembro.user_id}`,
    }));
}
