"use client";

/**
 * Actividad: qué ofertas se mueven y cuáles se han quedado quietas, con lo que se puede
 * hacer con ellas ahí mismo. Debajo, para quien administra, lo que ha cambiado en el
 * equipo; y para quien lo pida, movimiento a movimiento.
 */

import * as React from "react";
import dynamic from "next/dynamic";
import { PanelError } from "@/components/console/panel";
import { FraseBanda } from "@/components/layout/banda";
import { MARCO } from "@/components/layout/marco";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useMediaQuery } from "@/hooks/use-media-query";
import type { Organization, OrganizationMember } from "@/hooks/use-organization";
import { cn, formatNumber } from "@/lib/utils";
import { useActividad } from "../../_hooks/use-actividad";
import type { Destino } from "../../_lib/cambios-equipo";
import { nombreCorto } from "../../_lib/personas";
import { fraseActividad } from "../../_lib/pulsos";
import { FiltroPersonas } from "./filtro-personas";
import { OfertaAbierta } from "./oferta-abierta";
import { Pulsos } from "./pulsos";

const loading = () => <Skeleton className="h-64 w-full" />;
const Cambios = dynamic(() => import("./cambios").then((modulo) => modulo.Cambios), { loading });
const ActividadEquipo = dynamic(
  () => import("../../../direccion/_components/actividad-equipo").then((modulo) => modulo.ActividadEquipo),
  { loading },
);

export function ActividadView({
  organizacion,
  canManage,
  onVer,
}: {
  organizacion: Organization;
  canManage: boolean;
  /** Abre otra pestaña de Equipo donde se ve lo que cambió. */
  onVer: (...destino: Destino) => void;
}) {
  const actividad = useActividad(organizacion);
  const { pulso, persona, quien, ofertas, oferta, equipo, elegir, filtrar } = actividad;
  const ficha = React.useRef<HTMLElement>(null);
  // Al lado de la lista ya se ve; debajo de `xl` queda arriba, fuera de la vista.
  const alLado = useMediaQuery("(min-width: 80rem)");
  const abrir = (id: number, dia?: number) => {
    elegir(id, dia);
    if (!alLado) requestAnimationFrame(() => ficha.current?.scrollIntoView?.({ block: "nearest" }));
  };
  return (
    <div className="h-full overflow-y-auto">
      <div className="bg-rail xl:grid xl:grid-cols-[minmax(0,1fr)_26rem] xl:grid-rows-[auto_1fr]">
        <div className={cn(MARCO, "min-w-0 space-y-4 px-4 pt-3 pb-4 md:px-7 xl:col-start-1")}>
          <div aria-live="polite">
            {pulso.data ? (
              <FraseBanda {...fraseActividad(pulso.data, ofertas, quien)} />
            ) : pulso.isError ? null : (
              <Skeleton className="h-20 w-full max-w-lg rounded-md" />
            )}
          </div>
          <FiltroPersonas equipo={equipo} persona={persona?.user_id ?? null} onElegir={filtrar} />
        </div>
        {pulso.data && oferta ? (
          <div className="px-3 pb-4 xl:col-start-2 xl:row-span-2 xl:row-start-1 xl:py-2 xl:pr-6 xl:pl-0">
            <div className="xl:sticky xl:top-2">
              <OfertaAbierta ref={ficha} actividad={actividad} pulso={pulso.data} oferta={oferta} />
            </div>
          </div>
        ) : null}
        <div className={cn(MARCO, "min-w-0 xl:col-start-1 xl:row-start-2")}>
          {pulso.isError ? (
            <div className="px-4 pb-6 md:px-7">
              <PanelError
                title="No se pudo cargar en qué anda el equipo"
                error={pulso.error}
                onRetry={() => void pulso.refetch()}
              />
            </div>
          ) : !pulso.data ? (
            <div aria-hidden="true" className="space-y-3 px-4 pb-6 md:px-7">
              {["a", "b", "c", "d", "e"].map((fila) => (
                <Skeleton key={fila} className="h-10 w-full" />
              ))}
            </div>
          ) : ofertas.length ? (
            <Pulsos actividad={actividad} desde={pulso.data.desde} onElegir={abrir} />
          ) : (
            <p className="text-tf-body text-rail-muted px-4 pb-8 md:px-7">
              {quien ? "Ni lleva ninguna ni ha tocado ninguna en dos semanas." : "Cada oferta que abras saldrá aquí."}
            </p>
          )}
        </div>
      </div>
      <div className="space-y-12 px-4 py-8 md:px-7">
        {pulso.data?.truncado ? (
          <p className="text-tf-meta text-muted-foreground">
            Son las {formatNumber(pulso.data.ofertas?.length)} que se abrieron antes: hay más.
          </p>
        ) : null}
        {canManage ? <Cambios organizationId={organizacion.id} onVer={onVer} /> : null}
        <PasoAPaso organizationId={organizacion.id} persona={persona} abierto={!canManage} />
      </div>
    </div>
  );
}

/** El listado entero, con cada movimiento y su hora. Se pide aparte: puede ser muy largo. */
function PasoAPaso({
  organizationId,
  persona,
  abierto,
}: {
  organizationId: number;
  persona: OrganizationMember | undefined;
  abierto: boolean;
}) {
  const [visto, setVisto] = React.useState(abierto);
  return (
    <section aria-labelledby="equipo-pasos" className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="equipo-pasos" className="font-display text-tf-title md:text-tf-display font-semibold">
          {persona ? `Cada movimiento de ${nombreCorto(persona)}` : "Cada movimiento"}
        </h2>
        <Button
          variant="outline"
          className="bg-card h-11 md:h-9"
          aria-expanded={visto}
          onClick={() => setVisto(!visto)}
        >
          {visto ? "Ocultar" : "Ver todos"}
        </Button>
      </div>
      {visto ? <ActividadEquipo organizationId={organizationId} usuario={persona?.user_id ?? null} /> : null}
    </section>
  );
}
