import { SpaceShellEsqueleto } from "@/components/layout/space-shell-esqueleto";
import { Skeleton } from "@/components/ui/skeleton";

/**
 * Esqueleto de ruta de Equipo: la cabecera del espacio (sin pestañas de
 * espacio: Equipo no tiene vistas en `SPACE_VIEWS`) y la forma de la página,
 * las pestañas y el bloque de la activa.
 */
export default function EquipoLoading() {
  return (
    <SpaceShellEsqueleto spaceKey="equipo">
      <div className="space-y-5">
        <Skeleton className="h-8 w-80" />
        <Skeleton className="h-[320px] w-full rounded-xl" />
      </div>
    </SpaceShellEsqueleto>
  );
}
