import { Skeleton } from "@/components/ui/skeleton";

/**
 * Esqueleto de ruta del Investigador: la cabecera y, centrada, la caja con sus
 * ejemplos debajo.
 */
export default function InvestigadorLoading() {
  return (
    <div className="space-y-4">
      <div className="space-y-2">
        <Skeleton className="h-6 w-40 rounded-sm" />
        <Skeleton className="h-4 w-80 max-w-full rounded-sm" />
      </div>
      <div className="mx-auto max-w-[45rem] space-y-4 pt-6">
        <Skeleton className="mx-auto h-6 w-96 max-w-full rounded-sm" />
        <Skeleton className="h-96 w-full rounded-xl" />
      </div>
    </div>
  );
}
