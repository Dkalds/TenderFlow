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

import * as React from "react";
import { ErrorDeAccion } from "@/components/console/aviso-reautenticacion";
import { Panel, PanelEmpty, PanelError, PanelTitle } from "@/components/console/panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useCerrarOtrasSesiones, useRevocarSesion, useSesiones } from "@/hooks/use-ajustes";
import { formatDateTime, formatRelativeTime } from "@/lib/utils";
import { type Sesion, sesionOlvidada } from "../../_lib/cuenta";
import { dispositivo } from "../../_lib/dispositivo";
import { Fila, LISTA_FILAS } from "./fila";

const SESIONES_A_LA_VISTA = 5;

function detalle(sesion: Sesion): string {
  const partes: string[] = [];
  if (sesion.last_seen_at && !sesion.actual) partes.push(`Usada ${formatRelativeTime(sesion.last_seen_at)}`);
  if (sesion.ip) partes.push(`Desde ${sesion.ip}`);
  if (sesion.created_at) partes.push(`Iniciada ${formatDateTime(new Date(sesion.created_at))}`);
  if (sesion.expires_at) {
    const caduca = new Date(sesion.expires_at);
    partes.push(caduca < new Date() ? "Caducada, pero aún recibe tus avisos" : `Caduca ${formatDateTime(caduca)}`);
  }
  return partes.join(" · ");
}

export function SesionesCard() {
  const { data, isPending, error, refetch } = useSesiones();
  const revocar = useRevocarSesion();
  const cerrarOtras = useCerrarOtrasSesiones();
  const sesiones = [...(data?.items ?? [])].sort((a, b) => Number(b.actual) - Number(a.actual));
  const hayOtras = sesiones.some((sesion) => !sesion.actual);
  const [todas, setTodas] = React.useState(false);
  const ocultas = todas ? 0 : Math.max(0, sesiones.length - SESIONES_A_LA_VISTA);

  return (
    <Panel>
      <PanelTitle
        as="h2"
        title="Sesiones abiertas"
        actions={
          hayOtras && (
            <Button size="sm" variant="outline" disabled={cerrarOtras.isPending} onClick={() => cerrarOtras.mutate()}>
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
        <PanelEmpty size="linea" title="Sin sesiones activas" hint="Solo aparecen las abiertas y sin caducar." />
      ) : (
        <ul className={LISTA_FILAS}>
          {sesiones.slice(0, sesiones.length - ocultas).map((sesion) => {
            const nombre = dispositivo(sesion.user_agent);
            return (
              <Fila
                key={sesion.id}
                titulo={
                  <>
                    {nombre}
                    {sesion.actual && (
                      <Badge variant="secondary" size="sm">
                        Esta sesión
                      </Badge>
                    )}
                  </>
                }
                detalle={detalle(sesion)}
                espera={sesionOlvidada([sesion]) !== undefined}
                accion={
                  !sesion.actual && (
                    <Button
                      size="sm"
                      variant="outline"
                      aria-label={`Cerrar la sesión de ${nombre}`}
                      disabled={revocar.isPending && revocar.variables === sesion.id}
                      onClick={() => revocar.mutate(sesion.id)}
                    >
                      Cerrar
                    </Button>
                  )
                }
              />
            );
          })}
        </ul>
      )}
      {sesiones.length > SESIONES_A_LA_VISTA && (
        <Button
          size="sm"
          variant="quiet"
          className="mt-3"
          aria-expanded={todas}
          onClick={() => setTodas((antes) => !antes)}
        >
          {todas ? "Ver menos" : `Ver las demás (${ocultas})`}
        </Button>
      )}
      {hayOtras && (
        <p className="text-tf-meta text-muted-foreground mt-3 text-pretty">
          Si no reconoces alguna, ciérrala y cambia la contraseña.
        </p>
      )}
      {(revocar.error || cerrarOtras.error) && (
        <div className="mt-3">
          <ErrorDeAccion error={cerrarOtras.error ?? revocar.error} accion="cerrar sesiones" />
        </div>
      )}
    </Panel>
  );
}
