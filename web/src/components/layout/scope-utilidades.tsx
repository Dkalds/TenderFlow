"use client";

import type * as React from "react";
import { CampanaDiferida, ExportarDiferido } from "@/components/layout/menus-diferidos";
import { BotonBuscar } from "@/components/layout/scope-barras";

/**
 * Contenido de la barra en Ajustes (`esPantallaDeCuenta`): solo Buscar. Ahí no
 * hay datos del mercado, así que «El ámbito no aplica» y «Actualizado hace…»
 * respondían a una pregunta que nadie hace.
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
  deCuenta,
  extraParams,
}: {
  filtersApply: boolean;
  deCuenta: boolean;
  extraParams: React.ComponentProps<typeof ExportarDiferido>["extraParams"];
}) {
  return (
    <div className="border-divider flex flex-none items-center gap-1 border-l pl-2.5 max-md:hidden">
      {/* «Exportar ámbito», no «Exportar» a secas: varias pantallas tienen su
          propia exportación con el corte de esa sección, y dos botones con la
          misma etiqueta a cuatro dedos de distancia no se distinguen. Este
          saca lo que gobierna esta barra — el ámbito activo. Sin ámbito, el
          rótulo de siempre. */}
      {!deCuenta && (
        <ExportarDiferido label={filtersApply ? "Exportar ámbito" : undefined} extraParams={extraParams} />
      )}
      <CampanaDiferida />
    </div>
  );
}
