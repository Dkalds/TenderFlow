"use client";

import * as React from "react";
import { cn } from "@/lib/utils";

/** Lo que cabe en tres líneas del panel lateral; por debajo no hay nada que recortar. */
const LARGO = 260;

/** Un texto de la fuente, recortado a tres líneas si es largo, con su «Leer completo». */
export function TextoRecortable({
  texto,
  recortar = true,
  className,
}: {
  texto: string;
  recortar?: boolean;
  className?: string;
}) {
  const [abierto, setAbierto] = React.useState(false);
  const largo = recortar && texto.length > LARGO;
  return (
    <>
      <p className={cn("text-pretty whitespace-pre-wrap", className, largo && !abierto && "line-clamp-3")}>{texto}</p>
      {largo && (
        <button
          type="button"
          aria-expanded={abierto}
          onClick={() => setAbierto((valor) => !valor)}
          className="text-tf-meta text-primary hover:text-foreground mt-0.5 rounded-sm font-medium transition-colors"
        >
          {abierto ? "Mostrar menos" : "Leer completo"}
        </button>
      )}
    </>
  );
}
