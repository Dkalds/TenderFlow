import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

/**
 * Lo que pintan Competencia › Empresas y › Revisión mientras llega su chunk o
 * su ruta: la columna del maestro y la ficha al lado, con las cotas de la
 * pantalla (`bleed`, sin relleno del cuerpo).
 *
 * Es el cuerpo del esqueleto que tenía la ruta `/empresas`. Lo comparten el
 * `loading` de `next/dynamic` de la página y el `loading.tsx` de la ruta, para
 * que la vista aparezca donde estaba su esqueleto y no salte al llegar.
 */
export function EmpresasEsqueleto() {
  return (
    <div className="flex h-full min-h-0 flex-col xl:flex-row" data-slot="empresas-esqueleto">
      <div className="border-divider flex w-full flex-none flex-col gap-2 p-4 xl:w-[560px] xl:border-r">
        <Skeleton className="mb-1 h-8 w-full rounded-md" />
        {Array.from({ length: 8 }).map((_, i) => (
          <Skeleton key={i} className="h-8 w-full rounded-md" />
        ))}
      </div>
      <div className="bg-card flex min-w-0 flex-1 flex-col gap-3 p-5">
        {/* Alturas en clase, no en `style`: el esqueleto llega en el HTML del
            servidor y una CSP sin `'unsafe-inline'` bloquea ese atributo (C2.8). */}
        {["h-[72px]", "h-[64px]", "h-[120px]", "h-[140px]"].map((alto) => (
          <Skeleton key={alto} className={cn("w-full rounded-xl", alto)} />
        ))}
      </div>
    </div>
  );
}
