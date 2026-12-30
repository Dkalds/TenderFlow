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

/** Una tarjeta del tablero mientras carga: plazo, órgano y título, importe y pie. */
export function TarjetaEsqueleto() {
  return (
    <div className="border-divider bg-card space-y-3 rounded-xl border p-3">
      <Skeleton className="h-4 w-24 rounded-sm" />
      <div className="space-y-2">
        <Skeleton className="h-3 w-3/4 rounded-sm" />
        <Skeleton className="h-2.5 w-full rounded-sm" />
      </div>
      <Skeleton className="h-5 w-28 rounded-sm" />
      <Skeleton className="h-2.5 w-2/3 rounded-sm" />
    </div>
  );
}

/**
 * Esqueleto del tablero de Oportunidades con las bandas de `TableroView`: la
 * tira de cifras y una columna por fase con sus dos tarjetas de carga (en móvil,
 * el selector y una sola), a las mismas alturas que pinta la vista mientras sus
 * consultas están pendientes. Así el relevo con la vista no mueve nada.
 */
export function TableroEsqueleto() {
  return (
    <div data-slot="tablero-esqueleto" className="flex h-full min-h-0 flex-col">
      <div className="grid flex-none grid-cols-2 gap-x-6 px-4 pt-3 pb-3 md:flex md:gap-x-12 md:px-6 md:pt-4">
        {Array.from({ length: METRICAS }, (_, indice) => (
          <div
            key={indice}
            className={cn("flex h-20 flex-col justify-between py-1 md:w-44", indice === 2 && "max-md:hidden")}
          >
            <Skeleton className="h-2.5 w-24 rounded-sm" />
            <Skeleton className="h-6 w-32 rounded-sm" />
            <Skeleton className="h-2.5 w-36 max-w-full rounded-sm" />
          </div>
        ))}
      </div>
      <div className="border-divider flex flex-none gap-1.5 overflow-hidden border-b px-3 py-2 md:hidden">
        <Skeleton className="h-11 w-28 flex-none rounded-md" />
        <Skeleton className="h-11 w-36 flex-none rounded-md" />
        <Skeleton className="h-11 w-24 flex-none rounded-md" />
      </div>
      <div className="flex min-h-0 flex-1 overflow-hidden md:gap-2 md:px-6 md:pt-1 md:pb-4">
        {Array.from({ length: COLUMNAS }, (_, indice) => (
          <div
            key={indice}
            className={cn(
              "md:bg-muted/50 flex min-h-0 min-w-0 flex-1 flex-col md:min-w-56 md:rounded-xl",
              indice > 0 && "max-md:hidden",
            )}
          >
            <div className="flex-none px-4 pt-3 pb-1 md:px-3 md:pb-2">
              <Skeleton className="h-4 w-24 rounded-sm" />
              <Skeleton className="mt-1.5 h-1 w-full rounded-full max-md:hidden" />
            </div>
            <div className="flex flex-col gap-2 px-4 pt-2 md:px-2 md:pt-1">
              <TarjetaEsqueleto />
              <TarjetaEsqueleto />
            </div>
          </div>
        ))}
        <div className="bg-muted/50 w-11 flex-none rounded-xl max-md:hidden" />
      </div>
    </div>
  );
}
