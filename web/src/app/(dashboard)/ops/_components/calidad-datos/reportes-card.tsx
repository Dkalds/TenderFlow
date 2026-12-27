"use client";

/**
 * F6.2 — lo que los usuarios han marcado como mal desde una ficha.
 *
 * Es la otra mitad de la pantalla de Datos: los demás paneles dicen lo que la
 * máquina sabe que falta; éste, lo que una persona ha visto. Antes solo se
 * contaban por tipo, y un recuento no se puede atender: aquí va cada uno con
 * su expediente, a un clic, y lo que dejaron escrito.
 *
 * Cada uno dice en qué acabó: el cierre de la pasada lo contrasta con la fuente
 * (`scraper/reportes_dato.py`) y avisa a quien lo envió. Los abiertos y los que
 * no se pudieron contrastar los puede cerrar una persona, que también puede
 * cambiar lo que decidió la regla.
 */

import Link from "next/link";
import { useState } from "react";

import { Aviso, Panel, PanelEmpty, PanelError, PanelTitle } from "@/components/console/panel";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { TIPOS_REPORTE, type TipoReporte } from "@/hooks/use-reportar-dato";
import { ApiError } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { formatDateTime, formatNumber } from "@/lib/utils";
import { useReportesRecibidos, useResolverReporte } from "../../_hooks/use-revision";
import { AvisoRecorte, BotonesDecision } from "../cola";
import { motivoReporte } from "./reglas";

type Reporte = Schemas["ReporteRecibido"];

const ESTADO: Record<NonNullable<Reporte["estado"]>, string> = {
  corregido: "Corregido",
  coincide_con_la_fuente: "Coincide con la fuente",
  no_contrastable: "Sin contrastar",
};

const OPCIONES = [
  { aceptar: true, pedir: "Ya está corregido", confirmar: "Sí, estaba mal" },
  { aceptar: false, pedir: "El dato es correcto", confirmar: "Sí, es correcto" },
];

/** Lo que una persona puede hacer: nada si ya lo cerró otra, y no repetir lo que ya dice. */
function opcionesDe({ estado, regla }: Reporte) {
  if (estado && !regla) return [];
  return OPCIONES.filter((o) => estado !== (o.aceptar ? "corregido" : "coincide_con_la_fuente"));
}

function etiquetaTipo(tipo: string): string {
  return TIPOS_REPORTE[tipo as TipoReporte] ?? tipo;
}

export function ReportesCard() {
  const [confirmando, setConfirmando] = useState<{ id: number; aceptar: boolean } | null>(null);
  const resolver = useResolverReporte();
  const { data, isLoading, error, refetch } = useReportesRecibidos();
  const items = data?.items ?? [];
  const sinPermiso = error instanceof ApiError && error.status === 403;

  return (
    <Panel>
      <PanelTitle
        as="h2"
        title="Datos reportados por los usuarios"
        actions={
          data && data.total > 0 ? (
            <Badge variant={data.abiertos > 0 ? "warning" : "neutral"} size="sm">
              {data.abiertos > 0
                ? `${formatNumber(data.abiertos)} por contrastar`
                : `${formatNumber(data.total)} ${data.total === 1 ? "recibido" : "recibidos"}`}
            </Badge>
          ) : null
        }
      />
      {sinPermiso ? (
        <Aviso tone="info">Sólo los administradores pueden ver los reportes.</Aviso>
      ) : error ? (
        <PanelError
          variant="inline"
          title="No se pudieron cargar los reportes"
          error={error}
          onRetry={() => void refetch()}
        />
      ) : isLoading ? (
        <Skeleton className="h-16 w-full" />
      ) : items.length === 0 ? (
        <PanelEmpty
          size="sm"
          title="Nadie ha reportado nada"
          hint="Lo que alguien marque como erróneo desde la ficha de una licitación aparecerá aquí, con su comentario."
        />
      ) : (
        <ul className="divide-y divide-divider rounded-md border border-divider" aria-label="Reportes recibidos">
          {items.map((reporte) => (
            <li key={reporte.id} className="space-y-1 p-3">
              <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
                <p className="text-tf-body font-medium">{etiquetaTipo(reporte.tipo)}</p>
                <time dateTime={reporte.creado_en} className="tf-tnum text-tf-meta text-muted-foreground">
                  {formatDateTime(reporte.creado_en)}
                </time>
              </div>
              <p className="text-tf-meta text-muted-foreground">
                {reporte.titulo ? (
                  <Link
                    href={`/detalle?lic=${encodeURIComponent(reporte.licitacion_id)}`}
                    className="underline decoration-divider underline-offset-4 hover:text-foreground"
                  >
                    {reporte.titulo}
                  </Link>
                ) : (
                  "Este expediente ya no está en la base"
                )}{" "}
                · <span className="font-mono break-all">{reporte.licitacion_id}</span>
              </p>
              <p className="max-w-prose text-tf-body">
                {reporte.comentario ?? <span className="text-muted-foreground">Sin comentario</span>}
              </p>
              <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                <p className="text-tf-meta text-muted-foreground">
                  <span className="font-medium text-foreground">
                    {reporte.estado ? ESTADO[reporte.estado] : "Por contrastar con la fuente"}
                  </span>
                  {reporte.regla ? `: ${motivoReporte(reporte.regla)}` : null}
                  {reporte.resuelto_en ? ` · ${formatDateTime(reporte.resuelto_en)}` : null}
                </p>
                <BotonesDecision
                  opciones={opcionesDe(reporte)}
                  sujeto={`${etiquetaTipo(reporte.tipo)}, ${reporte.licitacion_id}`}
                  armada={confirmando?.id === reporte.id ? confirmando.aceptar : null}
                  ocupado={resolver.isPending}
                  onArmar={(aceptar) => setConfirmando(aceptar === null ? null : { id: reporte.id, aceptar })}
                  onConfirmar={(aceptar) =>
                    resolver.mutate({ id: reporte.id, aceptar }, { onSettled: () => setConfirmando(null) })
                  }
                />
              </div>
            </li>
          ))}
        </ul>
      )}
      <AvisoRecorte mostrados={items.length} total={data?.total} nota="Primero los que faltan por contrastar." />
    </Panel>
  );
}
