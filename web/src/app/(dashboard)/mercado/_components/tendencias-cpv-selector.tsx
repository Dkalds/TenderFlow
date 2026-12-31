"use client";

/**
 * Los CPV del gráfico: a la vez su leyenda y el mando que los pone y los quita.
 *
 * El color del punto sale del índice del CPV en la lista completa, no de su
 * posición entre los seleccionados: así un CPV conserva su color al marcarlo y
 * desmarcarlo, y coincide con el de su línea y el de su fila en la tabla.
 */

import { Button } from "@/components/ui/button";
import { Pista } from "@/components/ui/pista";
import { Skeleton } from "@/components/ui/skeleton";
import { getSeriesColor } from "@/lib/chart-colors";
import { cn } from "@/lib/utils";

import { nombreCpv, type CpvSeries } from "../_hooks/use-tendencias-cpv-view";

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
    <div
      role="group"
      aria-label="CPV en el gráfico"
      className="relative mb-4 flex flex-wrap gap-1.5 max-md:max-h-40 max-md:overflow-y-auto"
    >
      {allCpvs.map((cpvItem, idx) => {
        const puesto = effectiveCpvs.has(cpvItem.cpv);
        const color = getSeriesColor(idx);
        const nombre = nombreCpv(cpvItem);
        return (
          <Pista key={cpvItem.cpv} contenido={nombre}>
            <Button
              variant={puesto ? "secondary" : "quiet"}
              size="sm"
              aria-pressed={puesto}
              onClick={() => onToggle(cpvItem.cpv)}
              className={cn("max-w-full border", puesto && "border-transparent")}
            >
              {/* Lleno si está en el gráfico, hueco si no: el estado no va solo en el fondo. */}
              <svg aria-hidden="true" viewBox="0 0 10 10" className="size-2.5 shrink-0">
                <circle cx="5" cy="5" r="4" strokeWidth="2" stroke={color} fill={puesto ? color : "none"} />
              </svg>
              {nombre && <span className="max-w-[16rem] min-w-0 truncate">{nombre}</span>}
              <span className={cn("font-mono", nombre && "text-muted-foreground")}>{cpvItem.cpv}</span>
            </Button>
          </Pista>
        );
      })}
    </div>
  );
}
