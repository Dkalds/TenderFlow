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
import { formatDateTime } from "@/lib/utils";
import { useObservabilidad } from "../_hooks/use-observabilidad";
import { ComponentesGrid } from "./observabilidad/componentes-grid";
import { CspViolacionesCard } from "./observabilidad/csp-violaciones-card";
import { ErroresNavegadorCard } from "./observabilidad/errores-navegador-card";
import { EstadoSistemaCard } from "./observabilidad/estado-sistema-card";
import { GrafanaCard } from "./observabilidad/grafana-card";
import { SaludKpis } from "./observabilidad/salud-kpis";

export default function ObservabilidadView() {
  const { isAdmin } = useSession();
  const { health, isLoading, isError, isFetching, refetch, lastCheck, estado, componentes } = useObservabilidad();

  return (
    <div className="space-y-6">
      <div className="space-y-2">
        <h1 className="sr-only">Estado</h1>
        <SaludKpis estado={estado} componentes={componentes} commit={health?.commit} />
        <div className="text-tf-meta text-muted-foreground flex flex-wrap items-center justify-end gap-3">
          {lastCheck && <span className="tf-tnum">Comprobado el {formatDateTime(lastCheck)}</span>}
          <Button variant="outline" size="sm" onClick={refetch} disabled={isFetching}>
            {isFetching ? "Refrescando…" : "Refrescar"}
          </Button>
        </div>
      </div>

      <ComponentesGrid componentes={componentes} />

      {isAdmin && <ErroresNavegadorCard />}

      {isAdmin && <CspViolacionesCard />}

      <EstadoSistemaCard health={health} isLoading={isLoading} isError={isError} />

      <GrafanaCard />
    </div>
  );
}
