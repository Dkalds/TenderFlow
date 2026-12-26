import { Skeleton } from "@/components/ui/skeleton";

/**
 * El hueco de la pestaña «Favoritos» mientras llega: primero su código, que se
 * pide al abrirla, y después la lista. Es el mismo en las dos esperas para que
 * se vea una sola carga, y vive fuera del panel para no traerlo consigo.
 */
export function FavoritosCargando() {
  return (
    <div className="space-y-2">
      {[1, 2, 3].map((i) => (
        <Skeleton key={i} className="h-14 w-full rounded-md" />
      ))}
    </div>
  );
}
