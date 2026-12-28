"use client";

import { TriangleAlert } from "lucide-react";
import type { Schemas } from "@/lib/api-types";
import { formatDiaCorto } from "@/lib/utils";

/**
 * Avisa de que una fuente lleva días sin datos nuevos. No dice que no publique:
 * también pasa si la que falla es nuestra ingesta.
 *
 * «Actualizado hace…» es el máximo de todas las fuentes: con PLACSP congelado
 * y TED al día decía que todo iba bien. No se cierra: mientras dure, lo que se
 * ve en pantalla está incompleto.
 */
export function FranjaFuentesParadas({ fuentes }: { fuentes: Schemas["FuenteParada"][] }) {
  if (fuentes.length === 0) return null;
  return (
    <div
      role="status"
      data-slot="fuentes-paradas"
      className="border-warning/30 bg-warning/5 text-tf-meta flex flex-none items-start gap-2 border-b px-3.5 py-2"
    >
      <TriangleAlert className="text-warning mt-0.5 h-3.5 w-3.5 flex-none" aria-hidden="true" />
      <p className="text-foreground min-w-0">
        {fuentes.map((fuente) => (
          <span key={fuente.nombre} className="font-medium">
            Los datos de {fuente.nombre} llegan hasta el {formatDiaCorto(new Date(fuente.ultimo_dato))}.{" "}
          </span>
        ))}
        <span className="text-muted-foreground">Pueden faltar licitaciones y cambios posteriores.</span>
      </p>
    </div>
  );
}
