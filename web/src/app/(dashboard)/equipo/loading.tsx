import { SpaceShellEsqueleto } from "@/components/layout/space-shell-esqueleto";
import { Skeleton } from "@/components/ui/skeleton";

/**
 * Esqueleto de ruta de Equipo: la cabecera del espacio y el bloque de la
 * pestaña activa. Tres pestañas, las que ve cualquiera: «Integraciones» depende
 * del rol, que aquí todavía no se sabe.
 */
export default function EquipoLoading() {
  return (
    <SpaceShellEsqueleto spaceKey="equipo" pestanas={3}>
      <Skeleton className="h-[320px] w-full rounded-xl" />
    </SpaceShellEsqueleto>
  );
}
