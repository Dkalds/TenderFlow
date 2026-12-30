"use client";

/**
 * Los componentes del health: uno por cada pieza que la API mide, en una franja
 * al pie del veredicto.
 *
 * Cuatro estados y no dos. Con solo «OK» y «Error», un Redis sin configurar
 * —que es una decisión de despliegue, no una avería— salía en rojo, y un disco
 * con poco espacio no se distinguía de una base de datos caída.
 */

import { Badge } from "@/components/ui/badge";
import type { ComponenteSalud, EstadoComponente } from "./health-checks";

const INSIGNIA: Record<
  EstadoComponente,
  { texto: string; variant: "success" | "warning" | "destructive" | "neutral" }
> = {
  ok: { texto: "OK", variant: "success" },
  aviso: { texto: "Atención", variant: "warning" },
  error: { texto: "Error", variant: "destructive" },
  sin_dato: { texto: "Sin medir", variant: "neutral" },
};

/** Lo que la API manda cuando no mide. El valor literal sigue en la respuesta completa. */
const SIN_MEDIR: Record<string, string> = {
  unconfigured: "No está configurado en este entorno",
  unknown: "La API no da este dato aquí",
};

export interface ComponentesGridProps {
  /** Componentes ya leídos del health; vacío = no se pinta la sección. */
  componentes: ComponenteSalud[];
}

export function ComponentesGrid({ componentes }: ComponentesGridProps) {
  if (componentes.length === 0) return null;

  return (
    <section aria-labelledby="ops-componentes" className="border-divider border-t">
      <h2 id="ops-componentes" className="sr-only">
        Componentes
      </h2>
      <ul className="bg-divider grid gap-px sm:grid-cols-2 xl:grid-cols-4">
        {componentes.map((componente) => {
          const insignia = INSIGNIA[componente.estado];
          const enPalabras = SIN_MEDIR[componente.detalle.toLowerCase()];
          return (
            <li key={componente.clave} className="bg-card px-4 py-3 md:px-6">
              <div className="flex items-center justify-between gap-2">
                <span className="text-tf-body font-medium">{componente.nombre}</span>
                <Badge variant={insignia.variant} size="sm">
                  {insignia.texto}
                </Badge>
              </div>
              {enPalabras ? (
                <p className="text-tf-meta text-muted-foreground mt-0.5">{enPalabras}</p>
              ) : (
                // El valor tal como lo manda la API: es lo que se busca en un log.
                // Un «ok» a secas ya lo dice la insignia.
                componente.detalle.toLowerCase() !== "ok" && (
                  <p className="text-tf-meta text-muted-foreground mt-0.5 font-mono break-words">
                    {componente.detalle || "sin valor"}
                  </p>
                )
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
