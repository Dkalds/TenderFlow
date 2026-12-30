"use client";

/**
 * Volcado literal de `/api/v1/health`.
 *
 * Se pinta clave a clave y sin interpretar: es la tarjeta a la que se baja
 * cuando la cabecera y la rejilla de componentes no explican lo que pasa. El
 * veredicto lo da la cabecera; aquí no se repite.
 */

import { Panel, PanelError, PanelTitle } from "@/components/console/panel";
import { Skeleton } from "@/components/ui/skeleton";
import type { HealthResponse } from "./health-checks";

export interface EstadoSistemaCardProps {
  health: HealthResponse | undefined;
  isLoading: boolean;
  isError: boolean;
}

export function EstadoSistemaCard({ health, isLoading, isError }: EstadoSistemaCardProps) {
  return (
    <Panel>
      <PanelTitle title="Respuesta del chequeo de salud" hint="Tal como la devuelve la API, sin interpretar" />
      {isLoading ? (
        <div className="space-y-2">
          <Skeleton className="h-5 w-full" />
          <Skeleton className="h-5 w-3/4" />
          <Skeleton className="h-5 w-1/2" />
        </div>
      ) : isError ? (
        <PanelError
          variant="inline"
          title="No se pudo consultar el estado"
          message="La API no responde. Comprueba que el servicio esté levantado."
        />
      ) : (
        <details>
          <summary className="text-tf-meta text-muted-foreground hover:text-foreground cursor-pointer select-none">
            Ver la respuesta
          </summary>
          <dl className="divide-divider mt-2 divide-y">
            {Object.entries(health ?? {}).map(([key, value]) => (
              <div key={key} className="flex items-start justify-between gap-4 py-1.5">
                <dt className="text-tf-meta text-muted-foreground font-mono">{key}</dt>
                <dd className="text-tf-meta min-w-0 text-right font-mono break-all">
                  {typeof value === "object" ? JSON.stringify(value) : String(value)}
                </dd>
              </div>
            ))}
          </dl>
        </details>
      )}
    </Panel>
  );
}
