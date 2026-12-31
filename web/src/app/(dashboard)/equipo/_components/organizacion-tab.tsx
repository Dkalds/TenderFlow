"use client";

/**
 * Método: cómo decide y cómo trabaja el equipo. Las tareas con las que nace cada
 * oportunidad, las probabilidades de cada etapa, los pesos de la matriz go/no-go
 * (C6.4) y el informe semanal.
 *
 * Cada panel tiene su `id` y el resto de la consola enlaza al que toca.
 */

import * as React from "react";
import { useSaltoAlPanel } from "../_hooks/use-salto-al-panel";
import { InformeSemanalCard } from "./informe-semanal-card";
import { PesosGoNoGoCard } from "./pesos-go-no-go-card";
import { PlantillaTareasCard } from "./plantilla-tareas-card";
import { ProbabilidadesEtapaCard } from "./probabilidades-etapa-card";

export function OrganizacionTab({
  organizationId,
  canManage,
  isPersonal,
}: {
  organizationId: number;
  canManage: boolean;
  isPersonal: boolean;
}) {
  const contenido = React.useRef<HTMLDivElement>(null);
  useSaltoAlPanel(contenido, organizationId);
  return (
    <div ref={contenido} className="space-y-4">
      {!isPersonal && (
        <>
          <PlantillaTareasCard organizationId={organizationId} />
          <ProbabilidadesEtapaCard organizationId={organizationId} canManage={canManage} />
        </>
      )}
      {/* También en la personal: abre oportunidades y decide con estos pesos. */}
      <PesosGoNoGoCard organizationId={organizationId} canManage={canManage} />
      {/* Nace apagado: tiene que verse para que alguien lo encienda. */}
      <InformeSemanalCard organizationId={organizationId} canManage={canManage} />
    </div>
  );
}
