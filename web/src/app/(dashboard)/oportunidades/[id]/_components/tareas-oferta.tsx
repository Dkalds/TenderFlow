"use client";

import { useState } from "react";
import dynamic from "next/dynamic";
import { AgendaTareas } from "@/app/(dashboard)/mi-pipeline/_components/agenda/agenda-tareas";
import { PanelLoading } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { useRolActivo } from "@/hooks/use-organization";
import { ROLES_GESTION } from "@/lib/console-spaces";
import { FilaPlegable } from "./fila-plegable";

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
    <FilaPlegable
      id="tareas-oferta"
      titulo="Tareas de la oferta"
      pista="Quién hace qué y para cuándo"
      abierta={abierto}
      onAlternar={setAbierto}
      accion={
        direccion ? (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="text-muted-foreground max-md:mb-2 max-md:ml-7"
            aria-expanded={simular}
            onClick={() => setSimular(!simular)}
          >
            {simular ? "Ocultar capacidad" : "Ver capacidad y simular otra oferta"}
          </Button>
        ) : null
      }
      aviso={
        direccion && simular ? (
          <div className="border-divider border-t px-4 py-4 md:px-5">
            <CapacidadOferta organizationId={organizationId} />
          </div>
        ) : null
      }
    >
      <AgendaTareas pursuitId={pursuitId} />
    </FilaPlegable>
  );
}
