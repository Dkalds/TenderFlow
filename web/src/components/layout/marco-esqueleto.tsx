import { CABECERA_MARCO, MARCO, PESTANAS_MARCO } from "@/components/layout/marco";
import { Skeleton } from "@/components/ui/skeleton";
import { SPACE_VIEWS } from "@/lib/space-views";
import { cn } from "@/lib/utils";

/** `SpaceShellEsqueleto` de un espacio con `marco`: las cotas de su cabecera y el cuerpo sin relleno. */
export function EspacioMarcoEsqueleto({
  spaceKey,
  pestanas = SPACE_VIEWS[spaceKey]?.length ?? 0,
  children,
}: {
  spaceKey: string;
  /** Cuántas, si no son vistas del espacio (`pestanas` de `SpaceShell`). */
  pestanas?: number;
  children: React.ReactNode;
}) {
  return (
    <div data-slot="space-shell-esqueleto" className="flex h-full min-h-0 flex-col">
      <div className={cn("flex-none", MARCO)}>
        <div className={CABECERA_MARCO}>
          <div className="font-display text-tf-title flex h-[1lh] items-center">
            <Skeleton className="h-[0.8em] w-36 rounded-sm" />
          </div>
          <div className={PESTANAS_MARCO}>
            {Array.from({ length: pestanas }, (_, i) => (
              <span
                key={i}
                data-slot="pestana-esqueleto"
                className="flex h-10 items-center justify-center px-3 max-md:flex-auto md:h-8"
              >
                <Skeleton className="h-3 w-16 rounded-sm" />
              </span>
            ))}
          </div>
        </div>
      </div>
      <div className="min-h-0 flex-1 overflow-hidden">{children}</div>
    </div>
  );
}

/** Lo que se ve mientras carga una vista de ese espacio: la banda oscura de arriba y un panel debajo. */
export function VistaMarcoEsqueleto() {
  return (
    <div className="flex h-full flex-col overflow-hidden">
      <div className={cn(MARCO, "h-80 flex-none space-y-3 px-4 pt-5 md:px-7")}>
        <Skeleton className="h-9 w-56 rounded-md" />
        <Skeleton className="h-9 w-72 max-w-full rounded-md" />
        <Skeleton className="h-4 w-64 max-w-full rounded-sm" />
      </div>
      <div className="px-4 pt-5 md:px-6">
        <Skeleton className="h-[320px] w-full rounded-xl" />
      </div>
    </div>
  );
}
