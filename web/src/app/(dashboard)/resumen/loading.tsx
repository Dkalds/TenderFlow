import { CABECERA_ESPACIO } from "@/components/layout/space-shell-esqueleto";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

/**
 * Esqueleto de ruta del Resumen.
 *
 * Replica la rejilla real de `resumen-view.tsx` para que la carga no salte:
 * la cabecera con el asistente a la derecha y las tres primeras filas — lo de
 * hoy («Tu día» y la cola de cierre), lo tuyo («Para ti» y «Tus
 * oportunidades») y el mercado («Mercado hoy» y «Lo que sigues»). Altos
 * aproximados a 1440 px con datos, con la semana plegada, que es como abre.
 */
export default function ResumenLoading() {
  return (
    <div className="h-full min-h-0 overflow-hidden">
      <div className={cn(CABECERA_ESPACIO, "pb-4")}>
        <div className="flex-1 basis-48">
          <Skeleton className="h-6 w-36 rounded-sm md:h-7.5" />
          <Skeleton className="mt-1 hidden h-3.5 w-72 rounded-sm md:block" />
        </div>
        {/* Asistente */}
        <Skeleton className="h-10 w-full rounded-md sm:w-[380px]" />
      </div>
      <div className="flex flex-col gap-4 px-4 md:px-6">
        {/* Fila 1: Tu día y la cola de cierre */}
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
          <Skeleton className="h-[330px] w-full rounded-xl" />
          <Skeleton className="h-[330px] w-full rounded-xl" />
        </div>

        {/* Fila 2: Para ti y Tus oportunidades */}
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-[minmax(0,7fr)_minmax(0,5fr)]">
          <Skeleton className="h-[460px] w-full rounded-xl" />
          <Skeleton className="h-[460px] w-full rounded-xl" />
        </div>

        {/* Fila 3: Mercado hoy y Lo que sigues */}
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
          <Skeleton className="h-[480px] w-full rounded-xl" />
          <Skeleton className="h-[480px] w-full rounded-xl" />
        </div>
      </div>
    </div>
  );
}
