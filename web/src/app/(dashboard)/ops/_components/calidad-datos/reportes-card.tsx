"use client";

/**
 * F6.2 — lo que los usuarios han marcado como mal desde una ficha.
 *
 * Es la otra mitad de la pantalla de Datos: los demás paneles dicen lo que la
 * máquina sabe que falta; éste, lo que una persona ha visto. Antes solo se
 * contaban por tipo, y un recuento no se puede atender: aquí va cada uno con
 * su expediente, a un clic, y lo que dejaron escrito.
 *
 * Son los **recibidos**, no los abiertos: la tabla no guarda si alguien ya lo
 * atendió, y la tarjeta no lo promete.
 */

import Link from "next/link";

import { Aviso, Panel, PanelEmpty, PanelError, PanelTitle } from "@/components/console/panel";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { TIPOS_REPORTE, type TipoReporte } from "@/hooks/use-reportar-dato";
import { ApiError } from "@/lib/api-client";
import { formatDateTime, formatNumber } from "@/lib/utils";
import { useReportesRecibidos } from "../../_hooks/use-revision";
import { AvisoRecorte } from "../cola";

function etiquetaTipo(tipo: string): string {
  return TIPOS_REPORTE[tipo as TipoReporte] ?? tipo;
}

export function ReportesCard() {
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
            <Badge variant="neutral" size="sm">
              {formatNumber(data.total)} {data.total === 1 ? "recibido" : "recibidos"}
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
            </li>
          ))}
        </ul>
      )}
      <AvisoRecorte mostrados={items.length} total={data?.total} nota="Son los más recientes." />
    </Panel>
  );
}
