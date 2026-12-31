import { CUERPO_ESPACIO } from "@/components/layout/space-shell-esqueleto";
import { PanelEsqueleto } from "@/components/pursuits/panel-esqueleto";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

/** Las dos columnas de la ficha: lo que viene y, al lado, el equipo y cómo contrata. */
export const COLUMNAS = "grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_380px]";
export const CABECERA = "px-4 pt-3 pb-4 md:px-6 md:pt-4";

/** Lo de debajo de la cabecera mientras llega la ficha. */
export function CuerpoEsqueleto() {
  return (
    <div aria-hidden="true" className={cn("space-y-4", CUERPO_ESPACIO, "pt-0 md:pt-0")}>
      <Skeleton className="h-20 w-full rounded-xl max-lg:h-56" />
      <div className={COLUMNAS}>
        <PanelEsqueleto filas={6} />
        <PanelEsqueleto filas={4} />
      </div>
    </div>
  );
}

/** La ficha entera antes de que llegue su página: todavía no se sabe de quién es. */
export function FichaOrganoEsqueleto() {
  return (
    <div data-slot="ficha-organo-esqueleto" className="h-full overflow-hidden">
      <div className={cn(CABECERA, "space-y-3")}>
        <Skeleton className="h-3 w-20 rounded-sm" />
        <Skeleton className="h-7 w-80 max-w-full rounded-sm" />
        <Skeleton className="h-3 w-32 rounded-sm" />
      </div>
      <CuerpoEsqueleto />
    </div>
  );
}
