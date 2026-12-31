"use client";

import { useEffect, useState } from "react";
import dynamic from "next/dynamic";
import { AgendaTareas } from "@/app/(dashboard)/mi-pipeline/_components/agenda/agenda-tareas";
import { PanelLoading } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { useRolActivo } from "@/hooks/use-organization";
import { ROLES_GESTION } from "@/lib/console-spaces";
import { llevarA } from "@/lib/llevar-a";
import { ANCLA_TAREAS } from "../_lib/vistas";
import { useFicha } from "./ficha-contexto";
import { FilaPlegable } from "./fila-plegable";

const CapacidadOferta = dynamic(
  () => import("@/app/(dashboard)/direccion/_components/plan-equipo").then((m) => m.CapacidadOferta),
  { loading: () => <PanelLoading height={140} /> },
);

export function TareasOferta() {
  const { pursuit, abiertas, alternar } = useFicha();
  const [simular, setSimular] = useState(false);
  const rol = useRolActivo();
  const direccion = rol && ROLES_GESTION.has(rol);

  // El navegador busca el ancla antes de que este bloque exista. Y lo que va
  // encima (los criterios, los pasos) llega después y mueve el destino: se vuelve
  // a él con cada cambio de alto, hasta que la persona toca algo o pasa la carga.
  useEffect(() => {
    const contenido = document.getElementById(ANCLA_TAREAS)?.closest("[role=tabpanel]");
    if (!contenido || window.location.hash !== `#${ANCLA_TAREAS}`) return;
    const observador = new ResizeObserver(() => llevarA(ANCLA_TAREAS));
    observador.observe(contenido);
    const soltar = () => observador.disconnect();
    const plazo = setTimeout(soltar, 10_000);
    const gestos = ["wheel", "pointerdown", "keydown"];
    for (const gesto of gestos) window.addEventListener(gesto, soltar, { once: true, passive: true });
    return () => {
      soltar();
      clearTimeout(plazo);
      for (const gesto of gestos) window.removeEventListener(gesto, soltar);
    };
  }, []);

  return (
    <FilaPlegable
      id={ANCLA_TAREAS}
      titulo="Todas las tareas"
      abierta={abiertas.tareas}
      onAlternar={(abierta) => alternar("tareas", abierta)}
    >
      <AgendaTareas pursuitId={pursuit.id} />
      {direccion ? (
        <div className="border-divider mt-4 border-t pt-3">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="text-muted-foreground -ml-2"
            aria-expanded={simular}
            onClick={() => setSimular(!simular)}
          >
            {simular ? "Ocultar capacidad" : "Ver capacidad y simular otra oferta"}
          </Button>
          {simular ? <CapacidadOferta organizationId={pursuit.organization_id} /> : null}
        </div>
      ) : null}
    </FilaPlegable>
  );
}
