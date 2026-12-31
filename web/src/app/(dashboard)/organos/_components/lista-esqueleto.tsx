import { SUPERFICIE_PANEL } from "@/components/console/superficie";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

/** Una lista de órganos mientras llega. Sin `"use client"`: lo pinta también el `loading.tsx` de la ruta. */
export function ListaEsqueleto({ alta = false }: { alta?: boolean }) {
  return (
    <div data-slot="lista-organos-esqueleto" aria-hidden="true" className={cn(SUPERFICIE_PANEL, "overflow-hidden")}>
      <div className="border-divider h-11 border-b max-md:hidden" />
      {Array.from({ length: 6 }, (_, i) => (
        <div
          key={i}
          className={cn(
            "border-divider-subtle flex items-center gap-8 border-b px-4 last:border-b-0 md:px-5",
            alta ? "h-[86px] max-md:h-28" : "h-14 max-md:h-18",
          )}
        >
          <div className="min-w-0 flex-1 space-y-2">
            <Skeleton className="h-4 w-3/5 rounded-sm" />
            <Skeleton className="h-3 w-1/4 rounded-sm" />
          </div>
          <Skeleton className="h-4 w-1/3 rounded-sm max-md:hidden" />
          <Skeleton className="h-7 w-26 flex-none rounded-md" />
        </div>
      ))}
    </div>
  );
}
