"use client";

import { useEffect, useState } from "react";
import dynamic from "next/dynamic";
import { AgendaTareas } from "@/app/(dashboard)/mi-pipeline/_components/agenda/agenda-tareas";
import { PanelLoading } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { useRolActivo } from "@/hooks/use-organization";
import { ROLES_GESTION } from "@/lib/console-spaces";
import { llevarA } from "@/lib/llevar-a";
import { FilaPlegable } from "./fila-plegable";

const CapacidadOferta = dynamic(
  () => import("@/app/(dashboard)/direccion/_components/plan-equipo").then((m) => m.CapacidadOferta),
  { loading: () => <PanelLoading height={140} /> },
);

/** Ancla del bloque: la enlaza la carga del equipo en Dirección. */
const ANCLA = "tareas-oferta";

export function TareasOferta({ pursuitId, organizationId }: { pursuitId: number; organizationId: number }) {
  // Solo se monta en el navegador, con la oportunidad ya leída: aquí hay `window`.
  const [abierto, setAbierto] = useState(() => window.location.hash === `#${ANCLA}`);
  const [simular, setSimular] = useState(false);
  const rol = useRolActivo();
  const direccion = rol && ROLES_GESTION.has(rol);

  // El navegador busca el ancla antes de que este bloque exista. Y lo que va
  // encima (el contraste, el kit) llega después y mueve el destino: se vuelve a
  // él con cada cambio de alto, hasta que la persona toca algo o pasa la carga.
  useEffect(() => {
    const contenido = document.getElementById(ANCLA)?.closest("[role=tabpanel]");
    if (!contenido || window.location.hash !== `#${ANCLA}`) return;
    const observador = new ResizeObserver(() => llevarA(ANCLA));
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
      id={ANCLA}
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
