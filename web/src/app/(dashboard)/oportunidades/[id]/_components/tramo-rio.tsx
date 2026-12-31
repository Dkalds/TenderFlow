import { cn } from "@/lib/utils";
import { ANCHO_MOVIL, tramoVertical } from "../_lib/rio-ficha";

const ALTO = 60;

/** El trozo de río de una fila en móvil. El SVG se estira al alto que tenga la fila, así que casan. */
export function TramoRio({ anchos, i, seco = false }: { anchos: readonly number[]; i: number; seco?: boolean }) {
  return (
    <svg
      aria-hidden="true"
      viewBox={`0 0 ${ANCHO_MOVIL} ${ALTO}`}
      preserveAspectRatio="none"
      // El agua, un píxel de más: entre fila y fila no puede asomar el fondo. El
      // cauce seco es translúcido y ahí el solape se vería.
      className={cn("absolute inset-x-0 top-0 w-full", seco ? "h-full" : "h-[calc(100%+1px)]")}
    >
      {seco ? (
        <path d={tramoVertical(anchos, i, ALTO)} className="fill-rail-hover" />
      ) : (
        <>
          <path d={tramoVertical(anchos, i, ALTO, -2)} className="fill-orilla" />
          <path d={tramoVertical(anchos, i, ALTO)} className="fill-rio-1" />
          <path d={tramoVertical(anchos, i, ALTO, 8)} className="fill-rio-2" />
          <path d={tramoVertical(anchos, i, ALTO, 17)} className="fill-rio-3" />
        </>
      )}
    </svg>
  );
}
