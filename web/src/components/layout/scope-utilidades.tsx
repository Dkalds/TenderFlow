"use client";

import type * as React from "react";
import { CampanaDiferida, ExportarDiferido } from "@/components/layout/menus-diferidos";
import { BotonBuscar } from "@/components/layout/scope-barras";

/**
 * Contenido de la barra en Ajustes (`esPantallaDeCuenta`): solo Buscar. Ahí no
 * hay datos del mercado, así que «Actualizado hace…» respondía a una pregunta
 * que nadie hace.
 */
export function BarraDeCuenta({ onSearch }: { onSearch: () => void }) {
  return (
    <>
      <div className="flex-1" />
      <BotonBuscar onSearch={onSearch} />
    </>
  );
}

/**
 * El hueco del final de la barra: exportar y la campana. En móvil, «Exportar» va
 * en la hoja del ámbito y la campana, arriba.
 */
export function UtilidadesBarra({
  filtersApply,
  extraParams,
}: {
  filtersApply: boolean;
  extraParams: React.ComponentProps<typeof ExportarDiferido>["extraParams"];
}) {
  return (
    <div className="border-divider flex flex-none items-center gap-1 border-l pl-2.5 max-md:hidden">
      {/* «Exportar ámbito», no «Exportar» a secas: varias pantallas tienen su
          propia exportación con el corte de esa sección, y dos botones con la
          misma etiqueta a cuatro dedos de distancia no se distinguen. Este
          saca lo que gobierna esta barra, el ámbito activo; sin ámbito no
          está, porque bajaba licitaciones que esa pantalla no enseña. Por
          debajo de `lg` queda el icono: con el texto, la campana se salía. */}
      {filtersApply && (
        <span className="contents max-lg:[&_button>span]:sr-only">
          <ExportarDiferido label="Exportar ámbito" extraParams={extraParams} />
        </span>
      )}
      <CampanaDiferida />
    </div>
  );
}
