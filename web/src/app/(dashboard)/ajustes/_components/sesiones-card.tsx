"use client";

/**
 * Sesiones — ver y cerrar cada una por separado, o todas las demás (C2.1).
 *
 * La sesión actual va la primera, se marca y **no se puede cerrar desde aquí**:
 * hacerlo sería un logout disfrazado de gestión, y ese botón ya está en el menú
 * de usuario, donde la gente lo espera.
 *
 * El último uso va delante de la fecha de inicio: es lo que dice si una sesión
 * que no reconoces está viva o es un portátil olvidado.
 */

import { ErrorDeAccion } from "@/components/console/aviso-reautenticacion";
import { Panel, PanelEmpty, PanelError, PanelTitle } from "@/components/console/panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useCerrarOtrasSesiones, useRevocarSesion, useSesiones } from "@/hooks/use-ajustes";
import type { SessionsResult } from "@/lib/api-types";
import { formatDateTime, formatRelativeTime } from "@/lib/utils";
import { dispositivo } from "../_lib/dispositivo";

type Sesion = NonNullable<SessionsResult["items"]>[number];

function detalle(sesion: Sesion): string {
  const partes: string[] = [];
  if (sesion.last_seen_at && !sesion.actual) partes.push(`Usada ${formatRelativeTime(sesion.last_seen_at)}`);
  if (sesion.ip) partes.push(`Desde ${sesion.ip}`);
  if (sesion.created_at) partes.push(`Iniciada ${formatDateTime(new Date(sesion.created_at))}`);
  if (sesion.expires_at) partes.push(`Caduca ${formatDateTime(new Date(sesion.expires_at))}`);
  return partes.join(" · ");
}

export function SesionesCard() {
  const { data, isPending, error, refetch } = useSesiones();
  const revocar = useRevocarSesion();
  const cerrarOtras = useCerrarOtrasSesiones();
  const sesiones = [...(data?.items ?? [])].sort((a, b) => Number(b.actual) - Number(a.actual));
  const hayOtras = sesiones.some((sesion) => !sesion.actual);

  return (
    <Panel id="sesiones" className="scroll-mt-4">
      <PanelTitle
        title="Sesiones abiertas"
        as="h2"
        actions={
          hayOtras && (
            <Button
              size="sm"
              variant="outline"
              disabled={cerrarOtras.isPending}
              onClick={() => cerrarOtras.mutate()}
            >
              Cerrar las demás
            </Button>
          )
        }
      />
      {isPending ? (
        <Skeleton className="h-24 w-full rounded-md" />
      ) : error ? (
        <PanelError
          variant="inline"
          title="No se pudieron cargar tus sesiones"
          error={error}
          onRetry={() => void refetch()}
        />
      ) : sesiones.length === 0 ? (
        // No debería pasar —quien lee esta pantalla tiene al menos su sesión—
        // pero un estado vacío mudo sería peor que uno que dice qué significa.
        <PanelEmpty
          size="sm"
          title="Sin sesiones activas"
          hint="Solo aparecen las sesiones abiertas y sin caducar."
        />
      ) : (
        <ul className="divide-y divide-divider">
          {sesiones.map((sesion) => {
            const nombre = dispositivo(sesion.user_agent);
            return (
              <li key={sesion.id} className="flex items-center justify-between gap-3 py-3 first:pt-0 last:pb-0">
                <div className="min-w-0">
                  <p className="flex flex-wrap items-center gap-2 text-tf-body font-medium">
                    {nombre}
                    {sesion.actual && (
                      <Badge variant="secondary" size="sm">
                        Esta sesión
                      </Badge>
                    )}
                  </p>
                  <p className="mt-0.5 text-tf-meta text-muted-foreground">{detalle(sesion)}</p>
                </div>
                {!sesion.actual && (
                  <Button
                    size="sm"
                    variant="outline"
                    aria-label={`Cerrar la sesión de ${nombre}`}
                    disabled={revocar.isPending && revocar.variables === sesion.id}
                    onClick={() => revocar.mutate(sesion.id)}
                  >
                    Cerrar
                  </Button>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {(revocar.error || cerrarOtras.error) && (
        <div className="mt-3">
          <ErrorDeAccion error={cerrarOtras.error ?? revocar.error} accion="cerrar sesiones" />
        </div>
      )}
    </Panel>
  );
}
