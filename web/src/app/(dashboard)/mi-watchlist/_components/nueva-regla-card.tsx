"use client";

/**
 * El alta por campos, para quien los prefiere, necesita un CPV o viene con ellos ya
 * puestos (`?prefill=`). El resto de criterios se añaden al editar la regla. Es un panel de la página y no una hoja lateral: al
 * simular una regla hace falta seguir viendo las que ya hay.
 */

import dynamic from "next/dynamic";
import { useEffect, useRef, type ComponentProps } from "react";
import { Panel, PanelTitle } from "@/components/console/panel";
import { Button } from "@/components/ui/button";

// El formulario, sus selectores y la simulación no se descargan mientras esté plegado.
const FormularioNuevaRegla = dynamic(() => import("./formulario-nueva-regla").then((m) => m.FormularioNuevaRegla), {
  loading: () => <p className="text-tf-meta text-muted-foreground">Cargando formulario…</p>,
});

export function NuevaReglaCard({
  onCerrar,
  ...props
}: ComponentProps<typeof FormularioNuevaRegla> & { onCerrar: () => void }) {
  const panel = useRef<HTMLDivElement>(null);
  // Va debajo de la banda: con poco alto se abría fuera de la vista. Y recoge el foco
  // del botón que lo abrió, que ya no está; el primer campo es la parada siguiente.
  useEffect(() => {
    panel.current?.focus({ preventScroll: true });
    panel.current?.scrollIntoView?.({ block: "nearest" });
  }, []);
  return (
    <div
      ref={panel}
      role="region"
      aria-label="Nueva regla de seguimiento"
      tabIndex={-1}
      className="scroll-mt-4 rounded-xl"
    >
      <Panel>
        <PanelTitle
          as="h2"
          title="Nueva regla de seguimiento"
          actions={
            <Button type="button" variant="ghost" size="sm" className="text-muted-foreground" onClick={onCerrar}>
              Cerrar
            </Button>
          }
        />
        <FormularioNuevaRegla {...props} />
      </Panel>
    </div>
  );
}
