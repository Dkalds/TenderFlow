"use client";

/** Los controles que van sobre el marco: opciones a la vista en un grupo, o en un desplegable. */

import { claseVistaMarco } from "@/components/layout/marco";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";

interface Props<T extends string> {
  etiqueta: string;
  opciones: readonly { value: T; label: string }[];
  valor: T;
  onCambiar: (valor: T) => void;
}

export function Grupo<T extends string>({ etiqueta, opciones, valor, onCambiar }: Props<T>) {
  return (
    <div
      role="group"
      aria-label={etiqueta}
      className="bg-rail-hover flex max-w-full [scrollbar-width:none] gap-0.5 overflow-x-auto rounded-xl p-1 [&::-webkit-scrollbar]:hidden"
    >
      {opciones.map((opcion) => (
        <button
          key={opcion.value}
          type="button"
          aria-pressed={opcion.value === valor}
          onClick={() => onCambiar(opcion.value)}
          className={claseVistaMarco(opcion.value === valor)}
        >
          {opcion.label}
        </button>
      ))}
    </div>
  );
}

export function Desplegable<T extends string>({ etiqueta, opciones, valor, onCambiar }: Props<T>) {
  return (
    <Select value={valor} onValueChange={(siguiente) => onCambiar(siguiente as T)}>
      <SelectTrigger
        aria-label={etiqueta}
        className="border-rail-line bg-rail-hover text-tf-body h-11 w-auto max-w-full gap-2 rounded-xl md:h-10"
      >
        <SelectValue />
      </SelectTrigger>
      {/* En un móvil, el nombre de un organismo es más largo que la pantalla: salta de línea. */}
      <SelectContent className="max-w-(--radix-select-content-available-width)">
        {opciones.map((opcion) => (
          <SelectItem key={opcion.value} value={opcion.value}>
            {opcion.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
