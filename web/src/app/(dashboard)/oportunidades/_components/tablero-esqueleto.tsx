import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

/** Las cifras de la tira de `TableroMetricas`. */
const METRICAS = 3;

/**
 * Las fases abiertas; «Cerradas» empieza plegada en su carril. No se cuenta
 * `FASES` para no arrastrar hasta un esqueleto los hooks de `use-pursuits`, que
 * es de donde ese módulo saca los estados.
 */
const COLUMNAS = 5;

/**
 * Esqueleto del tablero de Oportunidades con las bandas de `TableroView`: la
 * tira de cifras y una columna por fase con sus dos tarjetas de carga (en móvil,
 * el selector y una sola), a las mismas alturas que pinta la vista mientras sus
 * consultas están pendientes. Así el relevo con la vista no mueve nada.
 */
export function TableroEsqueleto() {
  return (
    <div data-slot="tablero-esqueleto" className="flex h-full min-h-0 flex-col">
      <div className="border-divider bg-card flex flex-none items-center gap-8 border-b px-4 py-2 max-md:justify-between">
        {Array.from({ length: METRICAS }, (_, indice) => (
          <Skeleton key={indice} className={cn("h-5 w-40 rounded-sm", indice === 2 && "max-md:hidden")} />
        ))}
      </div>
      <div className="border-divider flex flex-none gap-1.5 overflow-hidden border-b px-3 py-2 md:hidden">
        <Skeleton className="h-11 w-28 flex-none rounded-md" />
        <Skeleton className="h-11 w-36 flex-none rounded-md" />
        <Skeleton className="h-11 w-24 flex-none rounded-md" />
      </div>
      <div className="bg-divider flex min-h-0 flex-1 gap-px overflow-hidden">
        {Array.from({ length: COLUMNAS }, (_, indice) => (
          <div
            key={indice}
            className={cn(
              "bg-background flex min-h-0 min-w-0 flex-1 flex-col md:min-w-52",
              indice > 0 && "max-md:hidden",
            )}
          >
            <div className="flex-none px-3 pt-2.5 pb-2">
              <Skeleton className="h-4 w-24 rounded-sm" />
              <Skeleton className="mt-1.5 h-1 w-full rounded-full max-md:hidden" />
            </div>
            <div className="border-divider-subtle flex flex-col gap-2 border-t px-2.5 py-2.5">
              <Skeleton className="h-32 rounded-xl" />
              <Skeleton className="h-32 rounded-xl" />
            </div>
          </div>
        ))}
        <div className="bg-background w-11 flex-none max-md:hidden" />
      </div>
    </div>
  );
}
