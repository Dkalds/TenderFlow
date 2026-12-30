"use client";

/**
 * Los CPV del gráfico: a la vez su leyenda y el mando que los pone y los quita.
 *
 * El color del punto sale del índice del CPV en la lista completa, no de su
 * posición entre los seleccionados: así un CPV conserva su color al marcarlo y
 * desmarcarlo, y coincide con el de su línea y el de su fila en la tabla.
 */

import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { getSeriesColor } from "@/lib/chart-colors";
import { cn } from "@/lib/utils";

import type { CpvSeries } from "../_hooks/use-tendencias-cpv-view";

export function TendenciasCpvSelector({
  allCpvs,
  effectiveCpvs,
  onToggle,
  isLoading,
}: {
  allCpvs: CpvSeries[];
  /** Códigos CPV que se están pintando (la selección real o el arranque top-3). */
  effectiveCpvs: Set<string>;
  onToggle: (cpv: string) => void;
  isLoading: boolean;
}) {
  if (isLoading) return <Skeleton className="mb-4 h-16 w-full" />;
  return (
    <div role="group" aria-label="CPV en el gráfico" className="mb-4 flex max-h-40 flex-wrap gap-1.5 overflow-y-auto">
      {allCpvs.map((cpvItem, idx) => {
        const puesto = effectiveCpvs.has(cpvItem.cpv);
        const color = getSeriesColor(idx);
        return (
          <Button
            key={cpvItem.cpv}
            variant={puesto ? "secondary" : "quiet"}
            size="sm"
            aria-pressed={puesto}
            onClick={() => onToggle(cpvItem.cpv)}
            className={cn("border", puesto && "border-transparent")}
          >
            {/* Lleno si está en el gráfico, hueco si no: el estado no va solo en el fondo. */}
            <span
              aria-hidden="true"
              className="size-2.5 shrink-0 rounded-full border-2"
              style={{ borderColor: color, backgroundColor: puesto ? color : undefined }}
            />
            <span className="max-w-[16rem] truncate">{cpvItem.label || cpvItem.cpv}</span>
          </Button>
        );
      })}
    </div>
  );
}
