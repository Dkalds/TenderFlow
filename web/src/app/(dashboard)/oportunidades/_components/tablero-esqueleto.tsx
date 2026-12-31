import { MARCO } from "@/components/layout/marco";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

/*
 * Las medidas que comparten la vista y su esqueleto. Van aquí y no en la vista
 * porque `loading.tsx` las necesita y no debe cargar los hooks del tablero.
 */

/** La banda del río en escritorio; en un portátil encoge para que se vean tarjetas. */
export const ALTO_BANDA = "h-[25.25rem] [@media(max-height:52rem)]:h-80";
/** Las cinco fases y «Cerradas»: la misma rejilla en la tira de la banda y en las columnas. */
export const REJILLA_FASES = "grid grid-cols-[repeat(5,minmax(0,1fr))_9.375rem] gap-3 px-6";

/** Las fases abiertas. No se cuenta `FASES` para no arrastrar hasta aquí los hooks de `use-pursuits`. */
const FASES = [0, 1, 2, 3, 4];

/** Una tarjeta mientras carga: fecha, órgano y título, e importe. */
function TarjetaEsqueleto() {
  return (
    <div className="border-divider bg-card space-y-3 rounded-xl border p-3">
      <div className="flex gap-2">
        <Skeleton className="size-11 flex-none rounded-md" />
        <div className="flex-1 space-y-2 pt-1">
          <Skeleton className="h-3 w-full rounded-sm" />
          <Skeleton className="h-2.5 w-3/4 rounded-sm" />
        </div>
      </div>
      <Skeleton className="h-5 w-24 rounded-sm" />
    </div>
  );
}

function CuentaEsqueleto() {
  return (
    <div className="flex min-h-13 items-center gap-3 px-2.5">
      <Skeleton className="size-8 flex-none rounded-md" />
      <div className="flex-1 space-y-2">
        <Skeleton className="h-3 w-24 max-w-full rounded-sm" />
        <Skeleton className="h-2.5 w-16 rounded-sm" />
      </div>
    </div>
  );
}

function TitularEsqueleto() {
  return (
    <div className="space-y-3">
      <Skeleton className="h-9 w-56 rounded-md" />
      <Skeleton className="h-9 w-72 max-w-full rounded-md" />
      <Skeleton className="h-4 w-64 max-w-full rounded-sm" />
    </div>
  );
}

/**
 * Esqueleto de «En juego», con las dos disposiciones de la vista en CSS: la
 * banda con sus columnas desde `xl` y el río vertical por debajo. Así vale para
 * el HTML del servidor, que no sabe el ancho, y el relevo no mueve nada.
 */
export function TableroEsqueleto() {
  return (
    <div data-slot="tablero-esqueleto" className="h-full overflow-hidden">
      <div className="max-xl:hidden">
        <div className={cn(MARCO, ALTO_BANDA, "relative")}>
          <div className="px-7 pt-5">
            <TitularEsqueleto />
          </div>
          <div className={cn(REJILLA_FASES, "absolute inset-x-0 bottom-2")}>
            {FASES.map((fase) => (
              <CuentaEsqueleto key={fase} />
            ))}
          </div>
        </div>
        <div className={cn(REJILLA_FASES, "pt-3.5")}>
          {FASES.map((fase) => (
            <div key={fase} className="flex flex-col gap-2">
              <TarjetaEsqueleto />
              <TarjetaEsqueleto />
            </div>
          ))}
        </div>
      </div>
      <div className={cn(MARCO, "h-full px-4 pt-5 md:px-6 xl:hidden")}>
        <TitularEsqueleto />
        <div className="mt-6 pl-24">
          {FASES.map((fase) => (
            <div key={fase} className="flex h-22 items-center">
              <CuentaEsqueleto />
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
