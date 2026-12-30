import { Skeleton } from "@/components/ui/skeleton";

/**
 * Esqueleto de ruta del Investigador: el panel de la caja, con los ejemplos y las
 * opciones avanzadas al pie.
 */
export default function InvestigadorLoading() {
  return (
    <div className="space-y-4">
      <div className="space-y-2">
        <Skeleton className="h-6 w-40 rounded-sm" />
        <Skeleton className="h-4 w-80 rounded-sm" />
      </div>
      <Skeleton className="h-48 w-full rounded-xl" />
    </div>
  );
}
