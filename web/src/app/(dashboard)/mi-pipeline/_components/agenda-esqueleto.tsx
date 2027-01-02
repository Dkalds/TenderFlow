"use client";

/**
 * Lo que se ve mientras llega Pendiente, desde la ruta y desde su chunk. Mira la
 * URL porque por días abre con la banda de marco y en lista no la lleva.
 */

import { useSearchParams } from "next/navigation";
import { VistaMarcoEsqueleto } from "@/components/layout/marco-esqueleto";
import { CUERPO_ESPACIO, VistaEsqueleto } from "@/components/layout/space-shell-esqueleto";

export function AgendaEsqueleto() {
  const params = useSearchParams();
  if (params?.get("lista") !== "1" && params?.get("carril") !== "triaje") return <VistaMarcoEsqueleto />;
  return (
    <div className={CUERPO_ESPACIO}>
      <VistaEsqueleto />
    </div>
  );
}
