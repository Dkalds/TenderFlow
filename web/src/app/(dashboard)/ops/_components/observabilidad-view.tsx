"use client";

/**
 * Estado — si la API y lo que hay debajo responden (SRE).
 *
 * El módulo conserva el nombre de la ruta que absorbió (`/observabilidad`
 * redirige a `?vista=observabilidad`); la pestaña se llama «Estado», que es la
 * pregunta que contesta.
 *
 * Este fichero es sólo el orden de la pantalla. Los datos salen de
 * `_hooks/use-observabilidad.ts` y cada bloque vive en `observabilidad/`, con
 * la lectura del payload de health —que es lo único puro y lo único que se
 * puede probar sin montar nada— en `observabilidad/health-checks.ts`.
 *
 * El veredicto se da una vez, en la cabecera. La cola de errores no se repite
 * aquí: está en la tira de salud, encima de todas las vistas, y se trabaja en
 * Ejecuciones.
 */

import { Button } from "@/components/ui/button";
import { useSession } from "@/lib/auth";
import { cn, formatDateTime } from "@/lib/utils";
import { useObservabilidad } from "../_hooks/use-observabilidad";
import { ComponentesGrid } from "./observabilidad/componentes-grid";
import { CspViolacionesCard } from "./observabilidad/csp-violaciones-card";
import { ErroresNavegadorCard } from "./observabilidad/errores-navegador-card";
import { EstadoSistemaCard } from "./observabilidad/estado-sistema-card";
import { GrafanaCard } from "./observabilidad/grafana-card";
import { VeredictoSalud } from "./observabilidad/veredicto-salud";

export default function ObservabilidadView() {
  const { isAdmin } = useSession();
  const { health, isLoading, isError, isFetching, refetch, lastCheck, estado, componentes } = useObservabilidad();

  return (
    <div className="space-y-5">
      <h2 className="sr-only">Estado</h2>
      <VeredictoSalud
        estado={estado}
        componentes={componentes}
        commit={health?.commit}
        acciones={
          <>
            {lastCheck && (
              <p className="tf-tnum text-tf-meta text-muted-foreground">Comprobado el {formatDateTime(lastCheck)}</p>
            )}
            <Button variant="outline" size="sm" onClick={refetch} disabled={isFetching}>
              {isFetching ? "Refrescando…" : "Refrescar"}
            </Button>
          </>
        }
      >
        <ComponentesGrid componentes={componentes} />
      </VeredictoSalud>

      {/* Lo que se mira a diario, ancho; a lo que se baja a depurar, al lado. */}
      <div className={cn("grid items-start gap-5", isAdmin && "xl:grid-cols-[minmax(0,1fr)_22rem]")}>
        {isAdmin && (
          <div className="min-w-0 space-y-5">
            <ErroresNavegadorCard />
            <CspViolacionesCard />
          </div>
        )}
        <div className={cn("grid min-w-0 items-start gap-5 md:grid-cols-2", isAdmin && "xl:grid-cols-1")}>
          <EstadoSistemaCard health={health} isLoading={isLoading} isError={isError} />
          <GrafanaCard />
        </div>
      </div>
    </div>
  );
}
