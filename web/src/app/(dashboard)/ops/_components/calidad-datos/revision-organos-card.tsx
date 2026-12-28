"use client";

/**
 * Órganos dudosos (ADR-032 §C): grafías de un órgano de contratación que se
 * parecen a uno ya conocido, pero no lo bastante para juntarlas al vuelo.
 *
 * Juntar dos organismos distintos —los «Servicio de Salud» de dos
 * comunidades— mezcla dos historiales de contratación, y ese error no se ve en
 * la ficha. Por eso `services/organos_revision.py` solo junta con evidencia, y
 * aquí se ve con cuál y se puede cambiar:
 *
 * - **Es el mismo**: la grafía pasa a ser otro nombre del órgano conocido.
 * - **Es otro órgano**: queda como órgano propio.
 *
 * En los dos casos las licitaciones que esperaban con esa grafía reciben su
 * órgano, y el aviso dice cuántas. Mismo patrón que `revision-duplicados-card`.
 */

import { useState } from "react";

import { Aviso, Panel, PanelEmpty, PanelError, PanelTitle, ROTULO_DATO } from "@/components/console/panel";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { formatPercent } from "@/lib/utils";
import { useOrganosPendientes, useResolverOrgano } from "../../_hooks/use-revision";
import { AvisoRecorte, BotonesDecision, InsigniaPendientes } from "../cola";
import { motivoOrgano } from "./reglas";

type Pendiente = Schemas["OrganoPendiente"];

const OPCIONES = [
  { aceptar: true, pedir: "Es el mismo", confirmar: "Sí, juntarlos" },
  { aceptar: false, pedir: "Es otro órgano", confirmar: "Sí, separarlo" },
];

export function RevisionOrganosCard() {
  const [confirmando, setConfirmando] = useState<{ id: number; aceptar: boolean } | null>(null);
  const { data, isLoading, error, refetch } = useOrganosPendientes();
  const resolver = useResolverOrgano();

  const items: Pendiente[] = data?.items ?? [];
  const sinPermiso = error instanceof ApiError && error.status === 403;

  return (
    <Panel>
      <PanelTitle as="h2" title="Órganos dudosos" actions={<InsigniaPendientes n={data?.total} />} />
      <p className="text-tf-meta text-muted-foreground mb-3 max-w-prose">
        Nombres de órgano que se parecen a uno conocido. Se deciden solos con cada actualización de datos; si uno está
        mal, cámbialo aquí y se queda como tú digas.
      </p>
      {sinPermiso ? (
        <Aviso tone="info">Sólo los administradores pueden revisar los órganos.</Aviso>
      ) : error ? (
        <PanelError variant="inline" title="No se pudo cargar la cola" error={error} onRetry={() => void refetch()} />
      ) : isLoading ? (
        <Skeleton className="h-24 w-full" />
      ) : items.length === 0 ? (
        <PanelEmpty size="sm" title="No hay nada pendiente" hint="Ningún nombre de órgano espera una decisión." />
      ) : (
        <ul className="divide-divider border-divider divide-y rounded-md border" aria-label="Órganos dudosos">
          {items.map((item) => {
            const { id } = item;
            const decidido = item.estado === "accepted" ? true : item.estado === "rejected" ? false : null;
            // Sin candidato no hay con quién juntarla.
            const opciones = OPCIONES.filter(
              (o) => o.aceptar !== decidido && (!o.aceptar || item.candidato_organo_id != null),
            );
            return (
              <li key={id} className="flex flex-wrap items-center justify-between gap-3 p-3">
                <div className="grid min-w-0 grow basis-full gap-2 sm:basis-0 sm:grid-cols-2">
                  <div className="min-w-0">
                    <p className={ROTULO_DATO}>Nombre recibido</p>
                    <p className="text-tf-body font-medium">{item.nombre_original}</p>
                    {item.dir3 ? <p className="text-tf-meta text-muted-foreground font-mono">{item.dir3}</p> : null}
                  </div>
                  <div className="min-w-0">
                    <p className={ROTULO_DATO}>Se parece a</p>
                    <p className="text-tf-body font-medium">{item.candidato_nombre ?? "Sin candidato"}</p>
                    <p className="text-tf-meta text-muted-foreground">
                      {decidido === null || !item.regla ? (
                        <>Parecido {formatPercent((item.score ?? 0) * 100, 0)}</>
                      ) : (
                        <>
                          <span className="text-foreground font-medium">
                            {decidido ? "Es el mismo" : "Es otro órgano"}
                          </span>
                          : {motivoOrgano(item.regla)}
                        </>
                      )}
                    </p>
                  </div>
                </div>
                <BotonesDecision
                  opciones={opciones}
                  sujeto={item.nombre_original}
                  armada={confirmando?.id === id ? confirmando.aceptar : null}
                  ocupado={resolver.isPending}
                  onArmar={(aceptar) => setConfirmando(aceptar === null ? null : { id, aceptar })}
                  onConfirmar={(aceptar) => resolver.mutate({ id, aceptar }, { onSettled: () => setConfirmando(null) })}
                />
              </li>
            );
          })}
        </ul>
      )}
      <AvisoRecorte mostrados={items.length} total={data?.total} nota="Al decidir, entran los siguientes." />
    </Panel>
  );
}
