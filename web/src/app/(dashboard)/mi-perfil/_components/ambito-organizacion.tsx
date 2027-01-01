"use client";

/**
 * A qué acota el equipo lo que puntúa el Radar, en una línea.
 *
 * Es un ajuste del equipo y vive en Equipo › Empresa. Aquí se deja a la vista
 * porque acota el universo sobre el que actúa todo lo demás de esta página: unos
 * pesos impecables no encuentran licitaciones que la organización dejó fuera.
 */

import { EnlaceIr } from "@/components/console/panel";
import { RUTA_AMBITO_EQUIPO, type useAmbitoEquipo } from "@/hooks/use-ambito-equipo";

export function AmbitoOrganizacion({ ambito }: { ambito: ReturnType<typeof useAmbitoEquipo> }) {
  return (
    <p className="text-tf-meta text-muted-foreground flex flex-wrap items-baseline gap-x-2 gap-y-1">
      {/* Sin el dato no se afirma nada: no acotar es una respuesta, no lo que se dice mientras se carga o cuando falla. */}
      {ambito !== undefined && (
        <span>
          {ambito ? (
            <>
              Tu equipo acota el Radar: <span className="text-foreground font-medium">{ambito}</span>.
            </>
          ) : (
            "Tu equipo no acota el Radar."
          )}
        </span>
      )}
      <EnlaceIr href={RUTA_AMBITO_EQUIPO}>Cambiarlo en Equipo › Empresa</EnlaceIr>
    </p>
  );
}
