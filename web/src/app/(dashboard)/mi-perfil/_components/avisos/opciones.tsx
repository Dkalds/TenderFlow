"use client";

import { useId, type ReactNode } from "react";
import { cn } from "@/lib/utils";

/** Una de varias, siempre a la vista. Son `radio` del navegador: las flechas y el foco vienen con ellos. */
export function Opciones<T extends string>({
  etiqueta,
  valor,
  opciones,
  onElegir,
  className,
  claseOpcion,
}: {
  etiqueta: string;
  /** `null` si ninguna describe lo que hay. */
  valor: T | null;
  opciones: readonly { valor: T; texto: string; antes?: ReactNode; despues?: ReactNode }[];
  onElegir: (valor: T) => void;
  className: string;
  claseOpcion: (elegida: boolean) => string;
}) {
  const nombre = useId();
  return (
    <div role="radiogroup" aria-label={etiqueta} className={className}>
      {opciones.map((opcion) => (
        <label
          key={opcion.valor}
          id={`${nombre}${opcion.valor}`}
          className={cn(
            "text-tf-body has-focus-visible:ring-ring relative flex cursor-pointer items-center transition-colors has-focus-visible:ring-2",
            claseOpcion(opcion.valor === valor),
          )}
        >
          <input
            type="radio"
            aria-labelledby={`${nombre}${opcion.valor}`}
            name={nombre}
            value={opcion.valor}
            checked={opcion.valor === valor}
            onChange={() => onElegir(opcion.valor)}
            className="sr-only"
          />
          {opcion.antes}
          {opcion.texto} {opcion.despues}
        </label>
      ))}
    </div>
  );
}

/** Una opción suelta, con su borde. */
export const claseChip = (elegida: boolean) =>
  cn(
    "min-h-9 rounded-md border px-3 font-medium",
    elegida ? "border-primary bg-primary-selected" : "border-border hover:bg-primary-hover",
  );
