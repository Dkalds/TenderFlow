import { CABECERA_ESPACIO } from "@/components/layout/space-shell-esqueleto";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

/**
 * Carga de /detalle con la forma de la pantalla que llega: la cabecera, las
 * filas y el pie de paginación, a toda la altura del marco, para que al llegar
 * el dato nada salte de sitio.
 */
export default function DetalleLoading() {
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className={cn(CABECERA_ESPACIO, "border-divider flex-none border-b pb-3")}>
        <div className="flex-1 basis-48">
          <Skeleton className="h-7 w-48" />
          <Skeleton className="mt-2 hidden h-4 w-64 md:block [@media(max-height:42rem)]:hidden" />
        </div>
        <Skeleton className="h-8 w-full md:w-80" />
      </div>
      <div className="bg-card min-h-0 flex-1 space-y-3 overflow-hidden px-4 py-3 md:px-6">
        {Array.from({ length: 14 }, (_, i) => (
          <Skeleton key={i} className="h-12 w-full rounded-sm" />
        ))}
      </div>
      <div className="border-divider bg-card flex h-11 flex-none items-center gap-3 border-t px-4 md:px-6">
        <Skeleton className="h-4 w-40" />
        <div className="flex-1" />
        <Skeleton className="h-6 w-48" />
      </div>
    </div>
  );
}
