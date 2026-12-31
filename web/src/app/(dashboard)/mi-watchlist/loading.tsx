import { SpaceShellEsqueleto } from "@/components/layout/space-shell-esqueleto";
import { Skeleton } from "@/components/ui/skeleton";

/**
 * Esqueleto de ruta de Mi Watchlist con la forma de la página: el marco del
 * espacio, las dos pestañas, lo que ha cambiado en lo que sigues y, a dos
 * columnas desde `xl`, los resultados y las reglas.
 */
export default function MiWatchlistLoading() {
  return (
    <SpaceShellEsqueleto spaceKey="mi-watchlist" pestanas={2}>
      <Skeleton className="mb-6 h-[180px] w-full rounded-xl" />
      <div className="space-y-8 xl:grid xl:grid-cols-[minmax(0,1fr)_320px] xl:items-start xl:gap-6 xl:space-y-0">
        <div className="space-y-2">
          {Array.from({ length: 5 }, (_, i) => (
            <Skeleton key={i} className="h-20 w-full rounded-md" />
          ))}
        </div>
        <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-3 xl:grid-cols-1">
          {Array.from({ length: 3 }, (_, i) => (
            <Skeleton key={i} className="h-36 w-full rounded-xl" />
          ))}
        </div>
      </div>
    </SpaceShellEsqueleto>
  );
}
