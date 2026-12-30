"use client";

/**
 * El alta de una regla: su botón, que va en la cabecera del espacio, y el panel
 * que abre encima de los resultados.
 *
 * Es un panel de la página y no una hoja lateral: sin reglas es el primer paso
 * y tiene que verse sin pulsar nada, y al simular una regla hace falta seguir
 * viendo las que ya hay.
 */

import dynamic from "next/dynamic";
import { useEffect, useRef, type ComponentProps, type Ref } from "react";
import { Plus } from "lucide-react";
import { Panel, PanelTitle } from "@/components/console/panel";
import { Button } from "@/components/ui/button";

// El formulario, sus selectores y la simulación no se descargan mientras esté plegado.
const FormularioNuevaRegla = dynamic(() => import("./formulario-nueva-regla").then((m) => m.FormularioNuevaRegla), {
  loading: () => <p className="text-tf-meta text-muted-foreground">Cargando formulario…</p>,
});

const PANEL_ID = "alta-regla";

export function NuevaReglaBoton({
  ref,
  open,
  onToggle,
}: {
  ref: Ref<HTMLButtonElement>;
  open: boolean;
  onToggle: () => void;
}) {
  return (
    <Button
      ref={ref}
      type="button"
      size="sm"
      // Abierto, la acción de la pantalla pasa a ser «Añadir regla».
      variant={open ? "outline" : "default"}
      aria-label="Nueva regla de seguimiento"
      aria-expanded={open}
      aria-controls={open ? PANEL_ID : undefined}
      onClick={onToggle}
    >
      <Plus aria-hidden="true" />
      Nueva regla
    </Button>
  );
}

export function NuevaReglaCard({
  onCerrar,
  ...props
}: ComponentProps<typeof FormularioNuevaRegla> & {
  /** Sin él no se puede plegar: aún no hay ninguna regla y es lo que toca hacer. */
  onCerrar?: () => void;
}) {
  const panel = useRef<HTMLDivElement>(null);
  // El botón está en la cabecera, que no se desplaza: con la lista a medias, el
  // panel se abría fuera de la vista.
  useEffect(() => {
    panel.current?.scrollIntoView?.({ block: "nearest" });
  }, []);
  return (
    <div ref={panel} id={PANEL_ID} className="scroll-mt-4">
      <Panel>
        <PanelTitle
          as="h2"
          title="Nueva regla de seguimiento"
          actions={
            onCerrar && (
              <Button type="button" variant="ghost" size="sm" className="text-muted-foreground" onClick={onCerrar}>
                Cerrar
              </Button>
            )
          }
        />
        <FormularioNuevaRegla {...props} />
      </Panel>
    </div>
  );
}
