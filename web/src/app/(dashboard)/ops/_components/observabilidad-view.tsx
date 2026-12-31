"use client";

/**
 * Hoy — qué falla, qué espera una decisión y si la API y lo que hay debajo responden.
 *
 * El módulo conserva el nombre de la ruta que absorbió (`/observabilidad`
 * redirige a `?vista=observabilidad`); la pestaña se llama «Hoy».
 *
 * Este fichero es sólo el orden de la pantalla. Los datos salen de
 * `_hooks/use-observabilidad.ts` y cada bloque vive en `observabilidad/`, con
 * la lectura del payload de health —que es lo único puro y lo único que se
 * puede probar sin montar nada— en `observabilidad/health-checks.ts`.
 *
 * El veredicto del servicio se da una vez, en su cabecera. La cola de errores no
 * se repite aquí: está en la tira de salud, encima de todas las vistas, y se
 * trabaja en Ejecuciones.
 */

import { Button } from "@/components/ui/button";
import { useSession } from "@/lib/auth";
import { cn, formatDateTime } from "@/lib/utils";
import { useObservabilidad } from "../_hooks/use-observabilidad";
import { AltasCard } from "./observabilidad/altas-card";
import { AvisosCard } from "./observabilidad/avisos-card";
import { BaseDatosCard } from "./observabilidad/base-datos-card";
import { ComponentesGrid } from "./observabilidad/componentes-grid";
import { CorreosCard } from "./observabilidad/correos-card";
import { CspViolacionesCard } from "./observabilidad/csp-violaciones-card";
import { ErroresNavegadorCard } from "./observabilidad/errores-navegador-card";
import { EstadoSistemaCard } from "./observabilidad/estado-sistema-card";
import { PendientesCard } from "./observabilidad/pendientes-card";
import { VeredictoSalud } from "./observabilidad/veredicto-salud";

// `grid-cols-1`: sin columna base, una tabla ancha estira la página entera en el móvil.
const ANCHO_Y_LATERAL = "grid-cols-1 xl:grid-cols-[minmax(0,1fr)_22rem]";

export default function ObservabilidadView() {
  const { isAdmin } = useSession();
  const { health, isLoading, isError, isFetching, refetch, lastCheck, estado, componentes } = useObservabilidad();

  return (
    <div className="space-y-5">
      <h2 className="sr-only">Hoy</h2>

      {isAdmin && (
        <div className={cn("grid items-start gap-5", ANCHO_Y_LATERAL)}>
          <AvisosCard />
          <PendientesCard />
        </div>
      )}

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

      {isAdmin && (
        <>
          <AltasCard />
          <CorreosCard />
        </>
      )}

      {/* Lo que se mira a diario, ancho; a lo que se baja a depurar, al lado. */}
      <div className={cn("grid items-start gap-5", isAdmin && ANCHO_Y_LATERAL)}>
        {isAdmin && (
          <div className="min-w-0 space-y-5">
            <ErroresNavegadorCard />
            <CspViolacionesCard />
          </div>
        )}
        <EstadoSistemaCard health={health} isLoading={isLoading} isError={isError} />
      </div>

      {isAdmin && <BaseDatosCard />}
    </div>
  );
}
