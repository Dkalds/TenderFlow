"use client";

import { EnlaceIr } from "@/components/console/panel";
import { useOrganizacionPersonal } from "@/hooks/use-organization";

/**
 * Adónde ir cuando falta el NIF propio. La organización personal no lo declara:
 * mandar allí acaba en una pantalla sin ese panel, así que lleva a crear la de equipo.
 */
export function EnlaceDeclararNif({ className }: { className?: string }) {
  const personal = useOrganizacionPersonal();
  return (
    <EnlaceIr href={`/equipo?tab=organizacion#${personal ? "nueva-organizacion" : "nif"}`} className={className}>
      {personal ? "Crear una organización de equipo para declararlo" : "Declararlo en Equipo › Organización"}
    </EnlaceIr>
  );
}
