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
  leer = importeDeTexto,
  className,
  ...props
}: Omit<React.ComponentProps<typeof Input>, "type" | "value" | "onChange"> & {
  /** `undefined`, si el dueño distingue de un campo vacío lo que no se entiende: lo escrito se queda. */
  valor: number | null | undefined;
  /** `null` con el campo vacío o con algo que no es un importe. */
  onCambiar: (importe: number | null, texto: string) => void;
  /** Cómo se lee lo escrito, si admite más que cifras: «100 mil». */
  leer?: (texto: string) => number | null;
}) {
  const [texto, setTexto] = React.useState(textoDeImporte(valor));
  const [previo, setPrevio] = React.useState(valor);
  if (valor !== previo) {
    setPrevio(valor);
    // Lo que se está tecleando no se reescribe; lo que cambia desde fuera, sí, y vaciarlo es una de esas
    // cosas cuando lo escrito no se entendía: tecleando, ya estaría vacío.
    const vaciado = valor === null && previo === undefined;
    if (valor !== undefined && (vaciado || leer(texto) !== valor)) setTexto(textoDeImporte(valor));
  }
  return (
    <Input
      {...props}
      inputMode="decimal"
      autoComplete="off"
      className={cn("aria-invalid:border-destructive", className)}
      aria-invalid={(texto.trim() !== "" && leer(texto) == null) || undefined}
      value={texto}
      onChange={(event) => {
        setTexto(event.target.value);
        onCambiar(leer(event.target.value), event.target.value);
      }}
    />
  );
}
