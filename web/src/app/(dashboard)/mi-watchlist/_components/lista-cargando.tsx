import { Skeleton } from "@/components/ui/skeleton";

/**
 * El hueco de una lista de la pantalla mientras llega: primero su código, que
 * va aparte, y después los datos. Es el mismo en las dos esperas para que se
 * vea una sola carga, y vive fuera de las listas para no traerlas consigo.
 */
export function ListaCargando() {
  return (
    <div className="space-y-2">
      {[1, 2, 3, 4, 5].map((i) => (
        <Skeleton key={i} className="h-20 w-full rounded-md" />
      ))}
    </div>
  );
}
