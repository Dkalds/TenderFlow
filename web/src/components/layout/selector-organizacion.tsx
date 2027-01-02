"use client";

import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useActiveOrganizationId, useOrganizations, useOrganizationStore } from "@/hooks/use-organization";
import { ROLE_LABELS } from "@/app/(dashboard)/equipo/_lib/etiquetas";

/**
 * Selector de la organización activa en la cabecera de Equipo, que con
 * `alCambiar` puede preguntar antes. En el menú de cuenta se elige con las
 * opciones del propio menú (`menu-cuenta.tsx`).
 */
export function SelectorOrganizacion({
  alCambiar = (cambiar) => cambiar(),
}: {
  /** Recibe cómo cambiar, para hacerlo ya o después de preguntar. */
  alCambiar?: (cambiar: () => void) => void;
}) {
  const organizations = useOrganizations();
  const activeOrganizationId = useActiveOrganizationId();
  const setActiveOrganizationId = useOrganizationStore((state) => state.setActiveOrganizationId);

  return (
    <Select
      aria-label="Organización activa"
      value={activeOrganizationId != null ? String(activeOrganizationId) : "personal"}
      onValueChange={(value) => alCambiar(() => setActiveOrganizationId(value === "personal" ? null : Number(value)))}
      disabled={organizations.isLoading || !organizations.data?.length}
    >
      <SelectTrigger className="text-tf-meta h-8 font-medium" aria-label="Organización activa">
        <SelectValue placeholder="Organización personal" />
      </SelectTrigger>
      <SelectContent>
        {!organizations.data?.length && <SelectItem value="personal">Organización personal</SelectItem>}
        {organizations.data?.map((organization) => (
          <SelectItem key={organization.id} value={String(organization.id)}>
            {/* Lo elegido se pinta también en el botón: si no cabe, se corta el nombre y no el rol.
                En móvil el botón lleva solo el nombre. */}
            <span className="flex gap-1">
              <span className="truncate">{organization.name}</span>{" "}
              <span className="flex-none max-md:in-[button]:hidden">· {ROLE_LABELS[organization.role]}</span>
            </span>
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
