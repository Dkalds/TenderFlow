"use client";

import { useSearchParams } from "next/navigation";
import { EspacioMarcoEsqueleto } from "@/components/layout/marco-esqueleto";
import { CUERPO_ESPACIO, VistaEsqueleto } from "@/components/layout/space-shell-esqueleto";
import { AgendaEsqueleto } from "./_components/agenda-esqueleto";

/**
 * Esqueleto de ruta de la Agenda: el marco del espacio y, dentro, lo mismo que
 * pinta la página mientras llega el chunk de la vista (el `loading` de
 * `page.tsx`). Así el relevo ruta → página → vista no mueve nada.
 *
 * Es de cliente porque mira la vista: Pendiente abre con su banda y Renovaciones
 * lleva el relleno del cuerpo.
 */
export default function MiPipelineLoading() {
  const renovaciones = useSearchParams()?.get("vista") === "renovaciones";
  return (
    <EspacioMarcoEsqueleto spaceKey="mi-pipeline">
      {renovaciones ? (
        <div className={CUERPO_ESPACIO}>
          <VistaEsqueleto />
        </div>
      ) : (
        <AgendaEsqueleto />
      )}
    </EspacioMarcoEsqueleto>
  );
}
