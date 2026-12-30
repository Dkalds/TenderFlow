"use client";

import { usePursuitMetrics } from "@/hooks/use-pursuits";
import { hayFiltros, type FiltrosTablero } from "../_lib/filtros-tablero";
import { ExportarCrm } from "./exportar-crm";
import { TableroFiltros } from "./tablero-filtros";

/**
 * Los controles del tablero en la cabecera del espacio. Sin ninguna oportunidad
 * no hay qué filtrar ni qué exportar, y solo quitarían sitio a «Ir al Radar».
 * Lo dicen las métricas, que no llevan filtros; mientras no lleguen, se ven.
 */
export function TableroAcciones({
  filtros,
  onCambiar,
}: {
  filtros: FiltrosTablero;
  onCambiar: (cambio: Partial<FiltrosTablero>) => void;
}) {
  const porEstado = usePursuitMetrics().data?.oportunidades_por_estado;
  if (porEstado?.length && porEstado.every((fila) => fila.n === 0) && !hayFiltros(filtros)) return null;
  return (
    <>
      {/* En móvil los filtros se abren desde el tablero (`TableroMovil`):
          aquí quedaban fuera de la pantalla, a la derecha. */}
      <div className="flex-none max-md:hidden">
        <TableroFiltros filtros={filtros} onCambiar={onCambiar} />
      </div>
      {/* F6.3 — el tablero entero como CSV para el CRM. */}
      <ExportarCrm />
    </>
  );
}
