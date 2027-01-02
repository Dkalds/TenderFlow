import { MARCO } from "@/components/layout/marco";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

/** Esqueleto de ruta del Investigador: la banda con su caja y, debajo, los ejemplos y lo reciente. */
export default function InvestigadorLoading() {
  return (
    <div className="flex h-full flex-col overflow-hidden">
      <div className={cn(MARCO, "flex-none px-4 pt-2 pb-5 md:px-6")}>
        <Skeleton className="h-6 w-32 rounded-sm" />
        <Skeleton className="mt-4 h-24 w-full max-w-[40rem] rounded-md" />
        <Skeleton className="mt-5 h-13 w-full max-w-[61.25rem] rounded-xl" />
        <div className="h-72" />
      </div>
      <div className="grid gap-5 px-4 pt-5 md:px-6 lg:grid-cols-[minmax(0,1fr)_23.75rem]">
        <Skeleton className="h-96 rounded-xl" />
        <Skeleton className="h-40 rounded-xl" />
      </div>
    </div>
  );
}
