"use client";

/**
 * Lo que espera una decisión del administrador, con el enlace a su cola.
 *
 * Son las consultas que ya hacen las pestañas y la vista Datos, con su misma
 * caché. Una cola que no se pudo contar se nombra: callarla la daría por vacía.
 */

import Link from "next/link";
import { Panel, PanelEmpty, PanelError, PanelTitle } from "@/components/console/panel";
import { Skeleton } from "@/components/ui/skeleton";
import { formatNumber } from "@/lib/utils";
import { useQuality } from "../../_hooks/use-calidad-datos";
import { useReportesRecibidos } from "../../_hooks/use-revision";
import { usePendientesDeAcceso } from "../../_hooks/use-solicitudes-acceso";

const DATOS = "/ops?vista=calidad";
const ACCESOS = "/ops?vista=administracion";

export function PendientesCard() {
  const accesos = usePendientesDeAcceso();
  const calidad = useQuality({ staleTime: 60_000 });
  const reportes = useReportesRecibidos();

  const colas = [
    { nombre: "Personas que esperan acceso", href: ACCESOS, total: accesos.total, mas: accesos.truncado },
    { nombre: "Posibles duplicados", href: DATOS, total: calidad.data?.duplicados_pendientes },
    { nombre: "Órganos dudosos", href: DATOS, total: calidad.data?.organos_revision_pendiente },
    // Los demás reportes se contrastan solos con su fuente cada día.
    { nombre: "Datos marcados como erróneos, sin poder contrastar", href: DATOS, total: reportes.data?.por_decidir },
  ];
  const conTrabajo = colas.filter((cola) => cola.total);
  const sinContar = colas.filter((cola) => cola.total == null);

  return (
    <Panel>
      <PanelTitle title="Te espera a ti" as="h2" />
      {accesos.isLoading || calidad.isLoading || reportes.isLoading ? (
        <Skeleton className="h-24 w-full" />
      ) : (
        <>
          {conTrabajo.length > 0 && (
            <ul className="divide-divider divide-y">
              {conTrabajo.map((cola) => (
                <li key={cola.nombre}>
                  <Link
                    href={cola.href}
                    className="text-tf-body hover:text-primary flex min-h-9 items-center justify-between gap-3 py-1.5 transition-colors max-md:min-h-11"
                  >
                    <span className="min-w-0">{cola.nombre}</span>{" "}
                    <span className="tf-tnum font-medium">
                      {formatNumber(cola.total)}
                      {cola.mas && "+"}
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
          {sinContar.length > 0 ? (
            <PanelError
              variant="inline"
              title="Hay colas que no se han podido contar"
              message={sinContar.map((cola) => cola.nombre).join(", ")}
              onRetry={() => {
                void accesos.refetch();
                void calidad.refetch();
                void reportes.refetch();
              }}
            />
          ) : (
            conTrabajo.length === 0 && <PanelEmpty size="linea" title="Nada espera una decisión tuya" />
          )}
        </>
      )}
    </Panel>
  );
}
