import { MARCO } from "@/components/layout/marco";
import { PanelEsqueleto } from "@/components/pursuits/panel-esqueleto";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

/** Una vista mientras llega: la escena en oscuro con su frase y dos tarjetas debajo. */
export function VistaEsqueleto() {
  return (
    <div aria-hidden="true">
      <div className={cn(MARCO, "h-96 px-4 pt-6 md:px-7 lg:h-[24.125rem]")}>
        <Skeleton className="bg-rail-hover h-9 w-72 max-w-full rounded-sm" />
        <Skeleton className="bg-rail-hover mt-3 h-9 w-52 max-w-full rounded-sm" />
        <Skeleton className="bg-rail-hover mt-5 h-4 w-full max-w-md rounded-sm" />
      </div>
      <div className="grid items-start gap-4 px-4 pt-4 md:px-6 xl:grid-cols-[minmax(0,1fr)_23.25rem]">
        <PanelEsqueleto />
        <PanelEsqueleto filas={3} />
      </div>
    </div>
  );
}

/**
 * Esqueleto de la ficha de una oportunidad: la barra y la vista que se abre.
 *
 * Lo pintan el `loading.tsx` de ruta y `page.tsx` mientras `usePursuit` está
 * pendiente: la página es cliente y pide su dato al montarse, así que lo
 * primero que enseña después del esqueleto de ruta es su propio estado
 * pendiente. Con un solo componente para los dos el relevo no se ve.
 */
export function FichaEsqueleto() {
  return (
    <div data-slot="ficha-esqueleto" className="h-full overflow-hidden">
      <div className={cn(MARCO, "flex flex-wrap items-center justify-between gap-2 px-4 py-2")}>
        <Skeleton className="bg-rail-hover h-6 w-48 rounded-sm max-md:h-11" />
        <Skeleton className="bg-rail-hover h-11 w-full max-w-lg rounded-xl max-md:h-14" />
        <Skeleton className="bg-rail-hover hidden h-6 w-32 rounded-sm md:block" />
      </div>
      <VistaEsqueleto />
    </div>
  );
}
