import { SUPERFICIE_PANEL } from "@/components/console/superficie";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

/**
 * Un panel mientras carga: su título y las filas que va a tener, y no una losa
 * gris del alto del panel.
 */
export function PanelEsqueleto({ filas = 4 }: { filas?: number }) {
  return (
    <div aria-hidden="true" className={cn(SUPERFICIE_PANEL, "px-4 py-4 md:px-5")}>
      <Skeleton className="mb-5 h-4 w-40 rounded-sm" />
      <div className="divide-divider divide-y">
        {Array.from({ length: filas }, (_, indice) => (
          <div key={indice} className="flex items-center justify-between gap-6 py-3">
            <div className="min-w-0 flex-1 space-y-2">
              <Skeleton className="h-3 w-3/5 rounded-sm" />
              <Skeleton className="h-2.5 w-2/5 rounded-sm" />
            </div>
            <Skeleton className="h-3 w-16 flex-none rounded-sm" />
          </div>
        ))}
      </div>
    </div>
  );
}
