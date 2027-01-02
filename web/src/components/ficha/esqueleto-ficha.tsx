import { Skeleton } from "@/components/ui/skeleton";

/** La ficha de al lado mientras llega: guarda el sitio, y la lista no se ensancha y se encoge. */
export function EsqueletoFicha() {
  return (
    <div className="bg-card flex flex-1 flex-col gap-3 p-4" aria-busy="true">
      <Skeleton className="h-5 w-24" />
      <Skeleton className="h-7 w-full" />
      <Skeleton className="h-4 w-2/3" />
      <Skeleton className="mt-2 h-24 w-full" />
      <Skeleton className="h-64 w-full" />
    </div>
  );
}
