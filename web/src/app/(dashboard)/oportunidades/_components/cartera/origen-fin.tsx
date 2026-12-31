"use client";

/**
 * El matiz de una fecha de la cartera que no es una fecha publicada: de dónde
 * sale el fin de un contrato y que el nuevo concurso es una estimación (ADR-014).
 *
 * Es un `button` y no un `span` con `title` porque el `title` nativo no se
 * dispara con teclado: la explicación es dato, no decoración, y tiene que
 * alcanzarse tabulando.
 */
import { badgeVariants } from "@/components/ui/badge";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";
import { origenFin } from "@/lib/cartera";

export function Matiz({ que, texto, explicacion }: { que: string; texto: string; explicacion: string }) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <button
          type="button"
          aria-label={`${que} ${texto}: ${explicacion}`}
          className={cn(badgeVariants({ size: "sm" }), "tf-pressable diana-tactil hover:text-foreground")}
        >
          {texto}
        </button>
      </TooltipTrigger>
      <TooltipContent>{explicacion}</TooltipContent>
    </Tooltip>
  );
}

export function OrigenFin({ origen }: { origen: string | null | undefined }) {
  const info = origenFin(origen);
  return info ? <Matiz que="Fecha de fin" {...info} /> : null;
}
