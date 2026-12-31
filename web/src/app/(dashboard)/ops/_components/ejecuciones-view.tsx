"use client";

/**
 * Ejecuciones — qué pasó con lo que corre solo.
 *
 * De lo programado a lo que falló y espera a una persona: las tareas automáticas,
 * los pasos del cierre post-ingesta, la cola de trabajo a demanda, hasta dónde
 * llega la lectura de los pliegos en plazo y la cola de errores de la ingesta (que
 * antes vivía en Administración, entre los usuarios y las claves, y se anunciaba
 * desde otros tres sitios).
 *
 * La guarda de administrador viaja con la vista (ver la nota en
 * `administracion-view.tsx`): todas las consultas son de `/admin/*`.
 */

import { PanelError } from "@/components/console/panel";
import { Skeleton } from "@/components/ui/skeleton";
import { AdminGuard } from "@/components/admin-guard";
import { useEjecuciones } from "../_hooks/use-ejecuciones";
import { DlqCard } from "./ejecuciones/dlq-card";
import { IaCard } from "./ejecuciones/ia-card";
import { PasosCard } from "./ejecuciones/pasos-card";
import { PliegosCard } from "./ejecuciones/pliegos-card";
import { TareasCard } from "./ejecuciones/tareas-card";
import { TrabajosCard } from "./ejecuciones/trabajos-card";

export default function EjecucionesView() {
  return (
    <AdminGuard>
      <EjecucionesContent />
    </AdminGuard>
  );
}

function EjecucionesContent() {
  const { data, isLoading, error, refetch } = useEjecuciones();

  return (
    <div className="space-y-6">
      <h2 className="sr-only">Ejecuciones</h2>

      <TareasCard />

      {/* Con la consulta caída no se pinta ninguna tabla: una tabla vacía
          afirmaría que no hay pasos, que es otra cosa. */}
      {error ? (
        <PanelError title="No se pudieron cargar las ejecuciones" error={error} onRetry={() => void refetch()} />
      ) : isLoading || !data ? (
        <div className="space-y-4">
          <Skeleton className="h-[420px] w-full rounded-xl" />
          <Skeleton className="h-32 w-full rounded-xl" />
        </div>
      ) : (
        <>
          <PasosCard resumen={data} />
          <TrabajosCard resumen={data} />
        </>
      )}

      <PliegosCard />

      <DlqCard />

      {/* Aparte de los bloques de arriba: lo que gasta la IA que usan, y cómo apagarla. */}
      <IaCard />
    </div>
  );
}
