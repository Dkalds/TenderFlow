"use client";

import * as React from "react";
import { Input } from "@/components/ui/input";
import { importeDeTexto, textoDeImporte } from "@/lib/forms/valores";
import { cn } from "@/lib/utils";

/**
 * Campo de un importe en euros cuyo dueño guarda el número, no el texto.
 *
 * De texto y no `type="number"`: ahí «450.000» vale 450, y al teclear
 * «1.234.567» el navegador se come el segundo punto y entrega 1,234567.
 */
export function InputImporte({
  valor,
  onCambiar,
  className,
  ...props
}: Omit<React.ComponentProps<typeof Input>, "type" | "value" | "onChange"> & {
  valor: number | null;
  /** `null` con el campo vacío o con algo que no es un importe. */
  onCambiar: (importe: number | null) => void;
}) {
  const [texto, setTexto] = React.useState(textoDeImporte(valor));
  const [previo, setPrevio] = React.useState(valor);
  if (valor !== previo) {
    setPrevio(valor);
    // Lo que se está tecleando no se reescribe; lo que cambia desde fuera, sí.
    if (importeDeTexto(texto) !== valor) setTexto(textoDeImporte(valor));
  }
  return (
    <Input
      {...props}
      inputMode="decimal"
      autoComplete="off"
      className={cn("aria-invalid:border-destructive", className)}
      aria-invalid={(texto.trim() !== "" && importeDeTexto(texto) == null) || undefined}
      value={texto}
      onChange={(event) => {
        setTexto(event.target.value);
        onCambiar(importeDeTexto(event.target.value));
      }}
    />
  );
}
