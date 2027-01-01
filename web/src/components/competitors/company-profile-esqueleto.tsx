import { CABECERA_MARCO, MARCO } from "@/components/layout/marco";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

/**
 * Lo que pinta la ficha de empresa mientras llega: la cabecera y la banda sobre
 * el marco, con el sitio del mapa y de la tarjeta, y el primer bloque de debajo.
 *
 * Fichero propio y sin `"use client"` para que el `loading.tsx` de Competencia
 * lo pinte sin arrastrar `CompanyProfile` entero a su chunk.
 */
export function ProfileSkeleton() {
  return (
    <div data-slot="ficha-empresa-esqueleto" className="flex h-full flex-col overflow-hidden">
      <div className={cn("flex-none", MARCO)}>
        <div className={CABECERA_MARCO}>
          <Skeleton className="size-9 rounded-xl md:w-32" />
          <Skeleton className="h-6 w-56 max-w-full rounded-sm" />
        </div>
      </div>
      <PerfilEsqueleto />
    </div>
  );
}

/** Lo mismo sin la cabecera: las cifras ya están y falta su pestaña. */
export function PerfilEsqueleto() {
  return (
    <>
      <div className={cn("flex-none", MARCO)}>
        <div className="gap-5 px-4 pt-3 pb-5 md:px-6 xl:grid xl:grid-cols-[minmax(0,1fr)_24.25rem]">
          <div className="space-y-2">
            <Skeleton className="h-10 w-96 max-w-full rounded-md" />
            <Skeleton className="h-10 w-80 max-w-full rounded-md" />
            <Skeleton className="mt-4 h-10 w-64 max-w-full rounded-xl" />
            <Skeleton className="mt-4 aspect-[4/5] w-full rounded-xl md:aspect-[16/9]" />
          </div>
          <Skeleton className="h-full rounded-xl max-xl:hidden" />
        </div>
      </div>
      <div className="px-4 pt-9 md:px-6">
        <Skeleton className="h-80 w-full rounded-xl" />
      </div>
    </>
  );
}
