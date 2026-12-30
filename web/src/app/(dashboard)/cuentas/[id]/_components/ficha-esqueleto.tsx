import { CUERPO_ESPACIO } from "@/components/layout/space-shell-esqueleto";
import { PanelEsqueleto } from "@/components/pursuits/panel-esqueleto";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

/**
 * Esqueleto de la ficha de una cuenta.
 *
 * Lo pintan el `loading.tsx` de Cuentas (al abrir `/cuentas/123` desde otro
 * espacio) y `page.tsx` mientras `useFichaCuenta` está pendiente: con un solo
 * componente para los dos, el relevo de la ruta a la página no se ve.
 */
export function FichaCuentaEsqueleto() {
  return (
    <div data-slot="ficha-cuenta-esqueleto" className="flex h-full min-h-0 flex-col overflow-hidden">
      <div className="border-divider bg-card flex-none space-y-3 border-b px-4 pt-6 pb-5 md:px-6">
        <Skeleton className="h-3 w-24 rounded-sm" />
        <Skeleton className="h-7 w-80 max-w-full rounded-sm" />
      </div>
      <div className={cn("space-y-6", CUERPO_ESPACIO)}>
        <div>
          <Skeleton className="mb-5 h-4 w-64 max-w-full rounded-sm" />
          <Skeleton className="h-24 w-full rounded-xl" />
        </div>
        <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_360px]">
          <PanelEsqueleto filas={6} />
          <PanelEsqueleto filas={3} />
        </div>
      </div>
    </div>
  );
}
