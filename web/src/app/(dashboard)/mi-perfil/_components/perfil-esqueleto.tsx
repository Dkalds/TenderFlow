import { Skeleton } from "@/components/ui/skeleton";

/**
 * Lo que pinta Mi perfil mientras llega el perfil: la columna de la página con
 * sus primeros bloques. Lo comparten el `loading.tsx` de la ruta y el estado de
 * carga de la página. Sin `"use client"`: el `loading.tsx` es de servidor.
 */
export function PerfilEsqueleto() {
  return (
    <div className="grid grid-cols-1 gap-6 xl:grid-cols-[minmax(0,42rem)_minmax(0,1fr)] xl:items-start">
      <div className="space-y-4">
        <Skeleton className="h-8 w-48" />
        <Skeleton className="h-64 w-full rounded-xl" />
        <Skeleton className="h-48 w-full rounded-xl" />
      </div>
      <Skeleton className="h-[420px] w-full rounded-xl max-xl:hidden" />
    </div>
  );
}
