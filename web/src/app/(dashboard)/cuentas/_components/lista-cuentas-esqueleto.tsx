import { SUPERFICIE_PANEL } from "@/components/console/superficie";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

/** La rejilla de fichas, compartida con la lista para que el relevo no salte. */
export const REJILLA_CUENTAS = "grid gap-4 md:grid-cols-2 xl:grid-cols-3";

/**
 * Lo que pinta la lista de cuentas mientras llega. Fichero propio y sin
 * `"use client"`: el `loading.tsx` de Cuentas lo pinta sin arrastrar la lista
 * entera a su chunk, y la lista pinta el mismo, así que no salta.
 */
export function ListaCuentasEsqueleto() {
  return (
    <div data-slot="lista-cuentas-esqueleto" className={REJILLA_CUENTAS}>
      {[0, 1, 2].map((indice) => (
        <div key={indice} className={cn(SUPERFICIE_PANEL, "space-y-6 p-5")}>
          <Skeleton className="h-4 w-3/5 rounded-sm" />
          <div className="grid grid-cols-3 gap-4">
            <Skeleton className="h-8 rounded-sm" />
            <Skeleton className="h-8 rounded-sm" />
            <Skeleton className="h-8 rounded-sm" />
          </div>
          <Skeleton className="h-3 w-2/5 rounded-sm" />
        </div>
      ))}
    </div>
  );
}
