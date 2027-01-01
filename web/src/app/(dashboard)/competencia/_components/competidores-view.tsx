"use client";

/**
 * Competidores: quién gana, cuánto se reparte, a qué baja y quién se mueve.
 *
 * Primero el mapa con cuatro preguntas ya contestadas y el resumen de la empresa
 * elegida; debajo, lo que lo explica. Elegir una empresa en cualquier sitio la pone en
 * el resumen, y de ahí se pasa a su análisis completo (`competencia/empresa/[empresaId]`).
 *
 * El cuerpo vive aquí y no en un `page.tsx` de ruta propia: `/competidores` redirige con
 * un 308 a `/competencia?vista=competidores` (`next.config.ts`).
 */

import { useCallback } from "react";

import { PanelError } from "@/components/console/panel";
import { useSaltoAlPerfil } from "@/lib/llevar-a";
import { cn } from "@/lib/utils";

import { useCompetencia } from "../_hooks/use-competencia";
import { ID_RESUMEN, RESUMEN_DEBAJO } from "../_lib/resumen-empresa";
import { Bajas } from "./competidores/bajas";
import { SeLesAcaba, UltimosGanados } from "./competidores/contratos";
import { Mercado } from "./competidores/mercado";
import { Portada } from "./competidores/portada";
import { Segmentos } from "./competidores/segmentos";
import { Tabla } from "./competidores/tabla";
import { CompetidoresResolucion } from "./competidores-resolucion";
import { CompetidoresTruncado } from "./competidores-truncado";

export default function CompetidoresView() {
  const competencia = useCompetencia();
  const { data, error, pulsar, elegida, dice } = competencia;

  const irAlResumen = useSaltoAlPerfil(ID_RESUMEN, elegida != null);
  const desdeAbajo = useCallback(
    (nombre: string) => {
      pulsar(nombre);
      irAlResumen();
    },
    [pulsar, irAlResumen],
  );
  // En ancho el resumen está al lado del mapa; en estrecho, debajo y fuera de la vista.
  const desdeElMapa = useCallback(
    (nombre: string) => {
      pulsar(nombre);
      if (window.matchMedia(RESUMEN_DEBAJO).matches) irAlResumen({ siNoSeVe: true });
    },
    [pulsar, irAlResumen],
  );

  if (error)
    return (
      <div className="p-4 md:p-6">
        <PanelError title="No se pudieron cargar los competidores" error={error} onRetry={competencia.refetch} />
      </div>
    );

  return (
    <div className="flex h-full flex-col overflow-y-auto">
      <Portada competencia={competencia} onPulsarMapa={desdeElMapa} />
      {data && dice ? (
        <div
          aria-busy={competencia.desfasado}
          className={cn(
            "space-y-11 px-4 pt-9 pb-14 transition-opacity duration-150 md:px-6",
            competencia.desfasado && "opacity-60",
          )}
        >
          {/* Las cuotas solo son las del ámbito si se analizó entero y el maestro tiene
              resueltas las empresas. */}
          <div className="space-y-3 empty:hidden">
            <CompetidoresTruncado truncado={data.truncado} limite={data.limite_filas} />
            <CompetidoresResolucion />
          </div>
          <Mercado data={data} tramo={competencia.tramo} />
          <div className="grid items-start gap-x-5 gap-y-11 xl:grid-cols-2">
            <UltimosGanados competencia={competencia} onPulsar={desdeAbajo} />
            <SeLesAcaba competencia={competencia} onPulsar={desdeAbajo} />
          </div>
          <Bajas competencia={competencia} onPulsar={desdeAbajo} />
          <Segmentos competencia={competencia} onPulsar={desdeAbajo} />
          <Tabla competencia={competencia} onPulsar={desdeAbajo} />
        </div>
      ) : null}
    </div>
  );
}
