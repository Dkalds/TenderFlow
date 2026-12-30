"use client";

import { Columns3 } from "lucide-react";
import { toast } from "@/lib/toast";
import { buttonVariants } from "@/components/ui/button";
import { useBandejaComparacion } from "@/hooks/use-comparacion";
import { MAX_COMPARAR } from "@/hooks/use-comparar-fichas";
import { cn } from "@/lib/utils";

/**
 * F2.8 — marcar expedientes para comparar desde donde se estén mirando.
 *
 * El comparador de Detalle exige tener las filas en la misma tabla; con la
 * bandeja se elige uno en el Radar, otro en la watchlist y un tercero en su
 * ficha, y se comparan las fichas del pliego al final.
 *
 * Vive separado de `comparacion-bandeja.tsx` para que las pantallas que solo
 * montan este botón no arrastren el `Dialog` ni la tabla de comparación.
 *
 * Sin `className` es un `Button` outline `sm` de la consola; marcado, el tinte
 * primario /10 de «seleccionado».
 */
const CLASE_COMPARAR = cn(
  buttonVariants({ variant: "outline", size: "sm" }),
  "aria-pressed:border-primary-line-strong aria-pressed:bg-primary-selected aria-pressed:text-primary",
);

export function useMarcarParaComparar(id: string, titulo: string | null | undefined) {
  const marcado = useBandejaComparacion((s) => s.items.some((i) => i.id === id));
  const alternar = useBandejaComparacion((s) => s.alternar);
  return {
    marcado,
    alternar: () => {
      if (!alternar({ id, titulo: titulo ?? null })) {
        toast.error(`Ya hay ${MAX_COMPARAR} expedientes para comparar. Quita uno para añadir otro.`);
      }
    },
  };
}

export function CompararBoton({
  id,
  titulo,
  className,
}: {
  id: string;
  titulo: string | null | undefined;
  className?: string;
}) {
  const { marcado, alternar } = useMarcarParaComparar(id, titulo);
  return (
    <button
      type="button"
      aria-pressed={marcado}
      onClick={(event) => {
        event.stopPropagation();
        alternar();
      }}
      className={className ?? CLASE_COMPARAR}
    >
      <Columns3 className="h-3 w-3 shrink-0" aria-hidden="true" />
      {marcado ? "En comparación" : "Comparar"}
    </button>
  );
}
