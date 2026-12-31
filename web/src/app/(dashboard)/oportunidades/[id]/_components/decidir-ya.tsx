"use client";

import { cambioDeDecision, DecidirGoNoGo } from "@/components/pursuits/decidir-go-no-go";
import type { UpdatePursuitInput } from "@/hooks/use-pursuits";

/** «Decidir ya» de la ficha. Va aparte para que su popover no cargue con ella. */
export function DecidirYa({
  version,
  guardando,
  onGuardar,
}: {
  version: number;
  guardando: boolean;
  onGuardar: (cambio: UpdatePursuitInput, alGuardar: () => void) => void;
}) {
  return (
    <DecidirGoNoGo
      etiqueta="Decidir ya"
      guardando={guardando}
      onGuardar={(tomada, alGuardar) => onGuardar(cambioDeDecision(tomada, version), alGuardar)}
    />
  );
}
