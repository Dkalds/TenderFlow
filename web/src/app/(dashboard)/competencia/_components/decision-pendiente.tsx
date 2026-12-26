"use client";

import { Button } from "@/components/ui/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import type { ReviewItem } from "../_hooks/use-review-queue";

/** La similitud de una duda que espera y los dos botones que la resuelven. */
export function DecisionPendiente({
  item,
  onDecidir,
}: {
  item: ReviewItem;
  onDecidir: (ids: number[], accept: boolean, descripcion: string) => void;
}) {
  const score = Math.round((item.score ?? 0) * 100);
  return (
    <>
      {/* Barra neutra: la similitud informa, no alarma. */}
      <div className="flex items-center gap-2">
        <span className="bg-muted-foreground/15 block h-1 flex-1 overflow-hidden rounded-sm">
          <span className="bg-muted-foreground/60 block h-full" style={{ width: `${score}%` }} />
        </span>
        <span className="tf-tnum text-tf-meta text-muted-foreground w-8 text-right font-medium">{score}%</span>
      </div>
      <div className="flex justify-end gap-1.5">
        {/* Con texto y no con ✓/✕: en una cola donde cada clic reescribe el
            maestro, saber qué hace el botón no puede depender de dejar el ratón
            quieto encima. */}
        <Tooltip>
          <TooltipTrigger asChild>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => onDecidir([item.id], true, `Unida a «${item.candidato_nombre ?? "—"}»`)}
            >
              Unir
            </Button>
          </TooltipTrigger>
          <TooltipContent>Misma empresa: unir al candidato</TooltipContent>
        </Tooltip>
        <Tooltip>
          <TooltipTrigger asChild>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="text-muted-foreground"
              onClick={() =>
                onDecidir([item.id], false, `Creada como empresa nueva · «${item.nombre_original ?? "—"}»`)
              }
            >
              Nueva
            </Button>
          </TooltipTrigger>
          <TooltipContent>Empresa distinta: crear nueva</TooltipContent>
        </Tooltip>
      </div>
    </>
  );
}
