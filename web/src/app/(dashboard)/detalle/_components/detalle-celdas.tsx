"use client";

import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { COLUMNS } from "./detalle-columnas";

/** Piezas de las celdas de `DetalleFila`; viven aparte por el límite de líneas. */

/** Botón de filtro cruzado: CCAA y Tecnología filtran el ámbito al pulsarlos. */
export function FiltroCruzado({
  valor,
  texto = valor,
  activo,
  onToggle,
  className,
}: {
  valor: string;
  /** Lo que se lee, si no es el propio valor (los códigos de tecnología). */
  texto?: string;
  activo: boolean;
  onToggle: (valor: string) => void;
  className: string;
}) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <button
          type="button"
          aria-label={`Filtrar por ${texto}`}
          aria-pressed={activo}
          onClick={(event) => {
            event.stopPropagation();
            onToggle(valor);
          }}
          className={className}
        >
          {texto}
        </button>
      </TooltipTrigger>
      <TooltipContent>{`Filtrar por ${texto}`}</TooltipContent>
    </Tooltip>
  );
}

/**
 * El nombre de la columna, solo para el lector y solo en la tarjeta del móvil,
 * donde la cabecera no se pinta y el lector leía «942.990 €» sin decir de qué.
 * En escritorio lo anuncia la cabecera: `md:hidden` saca el rótulo del árbol
 * de accesibilidad para no repetirlo.
 */
export function RotuloMovil({ columna }: { columna: string }) {
  const rotulo = COLUMNS.find((c) => c.key === columna)?.label;
  return <span className="sr-only md:hidden">{rotulo}: </span>;
}
