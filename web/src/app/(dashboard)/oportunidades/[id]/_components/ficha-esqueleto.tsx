import { SUPERFICIE_PANEL } from "@/components/console/superficie";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

/**
 * Esqueleto de la ficha de una oportunidad: la cabecera con su título, el path
 * y las pestañas, el bloque de lo que toca y la columna de datos.
 *
 * Lo pintan el `loading.tsx` de ruta y `page.tsx` mientras `usePursuit` está
 * pendiente: la página es cliente y pide su dato al montarse, así que lo
 * primero que enseña después del esqueleto de ruta es su propio estado
 * pendiente. Con un solo componente para los dos el relevo no se ve.
 */
export function FichaEsqueleto() {
  return (
    <div data-slot="ficha-esqueleto" className="flex h-full min-h-0 flex-col overflow-hidden">
      <div className="border-divider bg-card border-b px-4 pt-4 pb-3 md:px-6">
        <Skeleton className="h-3 w-48 rounded-sm" />
        <Skeleton className="mt-4 h-6 w-full max-w-2xl rounded-sm" />
        <Skeleton className="mt-3 h-4 w-72 max-w-full rounded-sm" />
        <Skeleton className="mt-5 h-9 w-full rounded-md" />
        <div className="mt-4 flex gap-4">
          {[0, 1, 2, 3].map((pestana) => (
            <Skeleton key={pestana} className="h-6 w-16 rounded-md" />
          ))}
        </div>
      </div>
      <div className="grid items-start gap-6 px-4 pt-5 md:px-6 xl:grid-cols-[minmax(0,1fr)_340px]">
        <div className={cn(SUPERFICIE_PANEL, "space-y-4 px-5 py-5")}>
          <Skeleton className="h-5 w-64 max-w-full rounded-sm" />
          <div className="grid gap-x-10 gap-y-3 md:grid-cols-2">
            {[0, 1, 2, 3].map((paso) => (
              <Skeleton key={paso} className="h-3 w-4/5 rounded-sm" />
            ))}
          </div>
          <Skeleton className="h-9 w-40 rounded-md" />
        </div>
        <div className={cn(SUPERFICIE_PANEL, "hidden space-y-5 px-4 py-4 xl:block")}>
          <Skeleton className="h-7 w-36 rounded-sm" />
          {[0, 1, 2].map((dato) => (
            <Skeleton key={dato} className="h-3 w-3/5 rounded-sm" />
          ))}
        </div>
      </div>
    </div>
  );
}
