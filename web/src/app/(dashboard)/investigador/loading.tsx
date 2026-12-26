import { Skeleton } from "@/components/ui/skeleton";

/**
 * Esqueleto de ruta del Investigador, en el orden de la pantalla: la caja de
 * consulta, la línea de los ejemplos y las opciones avanzadas, y el vacío. Sin tarjetas: la pantalla ya no las usa.
 */
export default function InvestigadorLoading() {
  return (
    <div className="space-y-4">
      <div className="space-y-2">
        <Skeleton className="h-6 w-40 rounded-sm" />
        <Skeleton className="h-4 w-80 rounded-sm" />
      </div>
      <Skeleton className="h-[108px] w-full rounded-xl" />
      <Skeleton className="h-24 w-full rounded-xl" />
      <Skeleton className="h-32 w-full rounded-xl" />
    </div>
  );
}
