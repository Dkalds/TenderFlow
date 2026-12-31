"use client";

import type * as React from "react";
import { CampanaDiferida, ExportarDiferido } from "@/components/layout/menus-diferidos";

/**
 * El hueco del final de la barra: exportar y la campana. Va fuera de la caja que
 * se desplaza, así que está siempre a la vista. En móvil, «Exportar» va en la
 * hoja del ámbito y la campana, arriba.
 */
export function UtilidadesBarra({
  filtersApply,
  extraParams,
}: {
  filtersApply: boolean;
  extraParams: React.ComponentProps<typeof ExportarDiferido>["extraParams"];
}) {
  return (
    <div className="border-divider flex flex-none items-center gap-1 border-l pr-3.5 pl-2.5 max-md:hidden">
      {/* «Exportar ámbito», no «Exportar» a secas: varias pantallas tienen su
          propia exportación con el corte de esa sección, y dos botones con la
          misma etiqueta a cuatro dedos de distancia no se distinguen. Este
          saca lo que gobierna esta barra, el ámbito activo; sin ámbito no
          está, porque bajaba licitaciones que esa pantalla no enseña. En una
          barra estrecha (con la ficha anclada) queda el icono. */}
      {filtersApply && (
        <span className="contents @max-4xl/barra:[&_button>span]:sr-only">
          <ExportarDiferido label="Exportar ámbito" extraParams={extraParams} />
        </span>
      )}
      <CampanaDiferida />
    </div>
  );
}
