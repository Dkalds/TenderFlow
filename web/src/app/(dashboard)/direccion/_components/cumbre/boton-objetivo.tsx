"use client";

/** Fijar o cambiar el objetivo del año, al lado de la cifra que se compara con él. */
import type * as React from "react";

import { Button } from "@/components/ui/button";
import { Diferido } from "@/components/ui/carga-diferida";
import type { PopoverObjetivoProps } from "./popover-objetivo";

/** El botón que abre el formulario: el mismo antes y después de que llegue Radix. */
export function DisparadorObjetivo({
  actual,
  texto,
  ...props
}: Pick<PopoverObjetivoProps, "actual" | "texto"> & React.ComponentProps<typeof Button>) {
  const discreto = actual != null || texto != null;
  return (
    <Button
      type="button"
      variant={discreto ? "link" : "default"}
      className={discreto ? "text-foreground h-11 px-1 underline" : "h-11"}
      {...props}
    >
      {texto ?? (actual == null ? "Fijar el objetivo del año" : "Cambiar el objetivo")}
    </Button>
  );
}

const cargarPopover = () => import("./popover-objetivo").then((modulo) => modulo.PopoverObjetivo);

export function BotonObjetivo(props: PopoverObjetivoProps) {
  return (
    <Diferido
      cargar={cargarPopover}
      props={props}
      abreCon="clic"
      disparador={(eventos) => (
        <DisparadorObjetivo
          actual={props.actual}
          texto={props.texto}
          aria-haspopup="dialog"
          aria-expanded={false}
          data-state="closed"
          {...eventos}
        />
      )}
    />
  );
}
