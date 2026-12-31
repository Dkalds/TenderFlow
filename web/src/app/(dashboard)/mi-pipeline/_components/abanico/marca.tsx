/**
 * La marca de un compromiso: la forma dice qué es y, en una oferta, el tamaño
 * dice cuánto. Va siempre `aria-hidden`: lo mismo se lee en el nombre accesible
 * de la tira y en la leyenda del pie.
 *
 * El color es el del texto que la rodea (`currentColor`), así que sirve sobre
 * cualquier tira y en los dos temas.
 */

import { CircleCheck, RefreshCcw } from "lucide-react";
import { cn } from "@/lib/utils";
import type { Marca } from "./abanico-texto";

/** Tres tamaños, a ojo distintos; con tres marcas, los tres caben en una tira cerrada. */
function ladoDe(importe: number | null | undefined): string {
  if (importe == null || importe < 100_000) return "size-3";
  return importe < 1_000_000 ? "size-4" : "size-5";
}

export function DibujoMarca({ marca, importe }: { marca: Marca; importe?: number | null }) {
  if (marca === "presentada") return <CircleCheck aria-hidden="true" className="size-4 flex-none" />;
  if (marca === "renovar") return <RefreshCcw aria-hidden="true" className="size-3.5 flex-none" />;
  if (marca === "tarea") return <span aria-hidden="true" className="block size-3 flex-none rounded-xs bg-current" />;
  return (
    <span
      aria-hidden="true"
      className={cn(
        "block flex-none rounded-full",
        ladoDe(importe),
        marca === "sin_decidir" ? "border-3 border-current" : "bg-current",
      )}
    />
  );
}
