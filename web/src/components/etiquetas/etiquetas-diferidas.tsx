"use client";

import type * as React from "react";
import { Tag } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Diferido } from "@/components/ui/carga-diferida";
import type { EtiquetasEditorProps } from "@/components/etiquetas/etiquetas-objeto";

/** El botón que abre el selector: el mismo antes y después de que llegue Radix. */
export function BotonEtiquetas({
  descripcion,
  soloIcono = false,
  ...props
}: Pick<EtiquetasEditorProps, "descripcion" | "soloIcono"> & React.ComponentProps<typeof Button>) {
  return (
    <Button
      type="button"
      variant="ghost"
      size={soloIcono ? "icon-sm" : "sm"}
      aria-label={`Etiquetas de ${descripcion}`}
      {...props}
    >
      <Tag aria-hidden="true" />
      {!soloIcono && "Etiquetas"}
    </Button>
  );
}

const cargarEditor = () => import("@/components/etiquetas/etiquetas-objeto").then((modulo) => modulo.EtiquetasEditor);

/** El selector con su popover fuera del First Load: para las fichas, que lo pintan cerrado. */
export function EtiquetasEditorDiferido(props: EtiquetasEditorProps) {
  return (
    <Diferido
      cargar={cargarEditor}
      props={props}
      abreCon="clic"
      disparador={(eventos) => (
        <BotonEtiquetas
          descripcion={props.descripcion}
          soloIcono={props.soloIcono}
          aria-haspopup="dialog"
          aria-expanded={false}
          data-state="closed"
          {...eventos}
        />
      )}
    />
  );
}
