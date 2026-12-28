"use client";

import * as React from "react";
import { SlidersHorizontal } from "lucide-react";
import { cn } from "@/lib/utils";
import { FASES, type FaseKey } from "../_lib/fases";
import { hayFiltros, type FiltrosTablero } from "../_lib/filtros-tablero";
import { TableroFiltros } from "./tablero-filtros";

/**
 * El tablero por debajo de `md`: una fase cada vez, elegida aquí, y los filtros
 * detrás de un botón. Seis columnas apiladas obligaban a pasar por todas las
 * tarjetas de una fase para llegar a la siguiente.
 */
export function TableroMovil({
  elegida,
  onElegir,
  recuento,
  filtros,
  onCambiar,
}: {
  elegida: FaseKey;
  onElegir: (fase: FaseKey) => void;
  /** Cuántas hay en cada fase, o `null` mientras no se sabe. */
  recuento: ReadonlyMap<FaseKey, number> | null;
  filtros: FiltrosTablero;
  onCambiar: (cambio: Partial<FiltrosTablero>) => void;
}) {
  const [abiertos, setAbiertos] = React.useState(false);
  const idPanel = React.useId();
  const filtrando = hayFiltros(filtros);

  // Las seis no caben: la elegida se trae a la vista.
  const refFases = React.useRef<HTMLDivElement>(null);
  React.useEffect(() => {
    refFases.current
      ?.querySelector<HTMLElement>('[aria-pressed="true"]')
      ?.scrollIntoView?.({ block: "nearest", inline: "nearest" });
  }, [elegida]);

  const boton =
    "tf-pressable text-tf-body inline-flex h-11 flex-none items-center gap-1.5 rounded-md border px-3 font-semibold";
  const marcado = "border-primary-line bg-primary-selected text-primary";
  const reposo = "border-divider bg-card text-foreground";

  return (
    <div className="border-divider bg-background sticky top-0 z-10 flex-none border-b md:hidden">
      <div className="flex items-center gap-2 py-2 pr-3">
        <div
          ref={refFases}
          role="group"
          aria-label="Fase"
          className="desvanecer-derecha flex min-w-0 flex-1 scroll-px-8 [scrollbar-width:none] gap-1.5 overflow-x-auto pr-8 pl-3 [&::-webkit-scrollbar]:hidden"
        >
          {FASES.map((fase) => (
            <button
              key={fase.key}
              type="button"
              aria-pressed={fase.key === elegida}
              onClick={() => onElegir(fase.key)}
              className={cn(boton, fase.key === elegida ? marcado : reposo)}
            >
              {fase.titulo}
              {recuento ? (
                <>
                  {" "}
                  <span className="tf-tnum font-medium">{recuento.get(fase.key) ?? 0}</span>
                </>
              ) : null}
            </button>
          ))}
        </div>
        <button
          type="button"
          aria-expanded={abiertos}
          aria-controls={abiertos ? idPanel : undefined}
          onClick={() => setAbiertos((previo) => !previo)}
          className={cn(boton, filtrando || abiertos ? marcado : reposo)}
        >
          <SlidersHorizontal className="h-4 w-4" aria-hidden="true" />
          Filtros
          {filtrando ? (
            <>
              {" "}
              <span className="sr-only">activos</span>
            </>
          ) : null}
        </button>
      </div>
      {abiertos ? (
        <div id={idPanel} className="px-3 pb-3">
          <TableroFiltros enPanel filtros={filtros} onCambiar={onCambiar} />
        </div>
      ) : null}
    </div>
  );
}
