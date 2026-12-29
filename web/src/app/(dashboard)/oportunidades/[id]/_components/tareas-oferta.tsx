"use client";

import { useState } from "react";
import dynamic from "next/dynamic";
import { AgendaTareas } from "@/app/(dashboard)/mi-pipeline/_components/agenda/agenda-tareas";
import { Panel, PanelLoading } from "@/components/console/panel";
import { useRolActivo } from "@/hooks/use-organization";
import { ROLES_GESTION } from "@/lib/console-spaces";

const CapacidadOferta = dynamic(
  () => import("@/app/(dashboard)/direccion/_components/plan-equipo").then((m) => m.CapacidadOferta),
  { loading: () => <PanelLoading height={140} /> },
);

export function TareasOferta({ pursuitId, organizationId }: { pursuitId: number; organizationId: number }) {
  const [abierto, setAbierto] = useState(false);
  const [simular, setSimular] = useState(false);
  const rol = useRolActivo();
  const direccion = rol && ROLES_GESTION.has(rol);
  return (
    <Panel id="tareas-oferta">
      <div className="text-tf-meta flex flex-wrap items-center justify-between gap-2">
        <button
          type="button"
          className="font-medium hover:underline"
          aria-expanded={abierto}
          onClick={() => setAbierto(!abierto)}
        >
          {abierto ? "Ocultar tareas" : "Planificar tareas de la oferta"}
        </button>
        {direccion && (
          <button
            className="text-primary hover:underline"
            type="button"
            aria-expanded={simular}
            onClick={() => setSimular(!simular)}
          >
            {simular ? "Ocultar capacidad" : "Ver capacidad y simular otra oferta"}
          </button>
        )}
      </div>
      {abierto && <AgendaTareas pursuitId={pursuitId} />}
      {direccion && simular && <CapacidadOferta organizationId={organizationId} />}
    </Panel>
  );
}
