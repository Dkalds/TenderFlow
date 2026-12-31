"use client";

import { ArrowDown, ArrowUp, X } from "lucide-react";
import { EnlaceIr, Segmented } from "@/components/console/panel";
import { FiltroEtiquetaSelect } from "@/components/etiquetas/filtro-etiqueta";
import { CABECERA_ESPACIO } from "@/components/layout/space-shell-esqueleto";
import { buttonVariants } from "@/components/ui/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { hrefEnPlazo } from "@/lib/enlaces-licitaciones";
import { useFilterParams } from "@/lib/filters";
import { cn } from "@/lib/utils";
import { ORDENES } from "./detalle-columnas";

const DENSIDADES = [
  { value: "comoda", label: "Cómoda" },
  { value: "compacta", label: "Compacta" },
] as const;

/**
 * Cabecera de la tabla: el título con la jerarquía de `SpaceShell` a la
 * izquierda y, agrupado a la derecha, lo que cambia la tabla: el recorte por
 * cierre, el orden, la etiqueta y la densidad.
 *
 * «Ordenar por» llega a los datos que no tienen cabecera que pulsar (órgano,
 * procedimiento, CCAA, CPV, expediente, publicación) y es también donde se ve
 * qué orden hay puesto, venga de aquí o de una cabecera. Exportar vive en la
 * barra del ámbito («Exportar ámbito»), con el mismo destino y los mismos
 * filtros.
 *
 * El recorte por cierre es la única pista de que la tabla no enseña el ámbito
 * entero: por eso lleva su propia «×» en vez de esconderse en un menú.
 */
export function DetalleBarra({
  cierreLabel,
  onClearCierre,
  orden,
  onOrdenar,
  compact,
  onCompactChange,
  etiqueta,
}: {
  cierreLabel: string | null;
  onClearCierre: () => void;
  orden: { id: string; desc: boolean } | null;
  onOrdenar: (orden: { id: string; desc: boolean } | null) => void;
  compact: boolean;
  onCompactChange: (compact: boolean) => void;
  /** F1.6 — filtro por etiqueta de favorito, sobre el listado entero (CU-28). */
  etiqueta?: { filtro: string; setFiltro: (filtro: string) => void };
}) {
  const enPlazo = hrefEnPlazo(useFilterParams());
  return (
    <header className={cn(CABECERA_ESPACIO, "border-divider flex-none border-b pb-3")}>
      <div className="min-w-0 flex-1 basis-48">
        <h1 className="font-display text-tf-title md:text-tf-display [@media(max-height:42rem)]:text-tf-title truncate font-semibold">
          Licitaciones
        </h1>
        <p className="text-tf-body text-muted-foreground hidden items-baseline gap-2 whitespace-nowrap md:flex [@media(max-height:42rem)]:hidden">
          <span className="truncate">Todo el histórico del ámbito, también las cerradas.</span>
          <EnlaceIr href={enPlazo} className="flex-none">
            Solo las que están en plazo
          </EnlaceIr>
        </p>
      </div>
      {/* `overflow-x-auto` y hijos `flex-none`: a 375 px el grupo no cabe y se
          desplaza él solo, no el documento. */}
      {/* El relleno compensado con margen deja sitio al anillo del foco, que el desplazamiento recorta. */}
      <div className="-my-1 flex [scrollbar-width:none] items-center gap-2 overflow-x-auto py-1 max-md:-mx-4 max-md:max-w-none max-md:basis-[calc(100%+2rem)] max-md:px-4 md:-mx-1 md:max-w-[calc(100%+0.5rem)] md:px-1 [&::-webkit-scrollbar]:hidden [&>*]:flex-none">
        {/* La «×» es decorativa: lo que el lector anuncia es la etiqueta más
            «quitar», y el tooltip lo dice al puntero y al foco. */}
        {cierreLabel && (
          <Tooltip>
            <TooltipTrigger asChild>
              <button
                type="button"
                onClick={onClearCierre}
                className={buttonVariants({ variant: "tinted", size: "xs", className: "gap-1.5" })}
              >
                {cierreLabel}
                <X className="h-3 w-3" aria-hidden="true" />
                <span className="sr-only">(quitar)</span>
              </button>
            </TooltipTrigger>
            <TooltipContent>Quitar el recorte por fecha de cierre</TooltipContent>
          </Tooltip>
        )}
        {etiqueta && (
          // Filtra en servidor: el listado, sus páginas y su total son los del
          // conjunto etiquetado entero, así que no hay «solo en esta página».
          <FiltroEtiquetaSelect value={etiqueta.filtro} onChange={etiqueta.setFiltro} />
        )}
        <label className="text-tf-meta text-muted-foreground flex items-center gap-1.5">
          Ordenar por
          <select
            value={orden?.id ?? ""}
            onChange={(event) =>
              onOrdenar(event.target.value ? { id: event.target.value, desc: orden?.desc ?? false } : null)
            }
            className={cn(
              "text-campo text-foreground md:text-tf-meta h-8 rounded-md border px-2 font-medium",
              orden ? "border-primary-line bg-primary-selected" : "border-border bg-card",
            )}
          >
            {/* Sin orden elegido la API devuelve lo publicado hace menos. */}
            <option value="">Más recientes</option>
            {ORDENES.map((opcion) => (
              <option key={opcion.key} value={opcion.key}>
                {opcion.label}
              </option>
            ))}
          </select>
        </label>
        {orden && (
          <Tooltip>
            <TooltipTrigger asChild>
              <button
                type="button"
                onClick={() => onOrdenar({ ...orden, desc: !orden.desc })}
                aria-label={orden.desc ? "Ordenar de menor a mayor" : "Ordenar de mayor a menor"}
                className="tf-pressable border-border bg-card text-foreground hover:bg-accent grid h-8 w-8 place-items-center rounded-md border"
              >
                {orden.desc ? (
                  <ArrowDown className="h-3.5 w-3.5" aria-hidden="true" />
                ) : (
                  <ArrowUp className="h-3.5 w-3.5" aria-hidden="true" />
                )}
              </button>
            </TooltipTrigger>
            <TooltipContent>Invertir el orden</TooltipContent>
          </Tooltip>
        )}
        <Segmented
          aria-label="Densidad de la tabla"
          size="xs"
          value={compact ? "compacta" : "comoda"}
          onChange={(densidad) => onCompactChange(densidad === "compacta")}
          options={DENSIDADES}
          // En móvil las filas son tarjetas: no hay densidad que elegir.
          className="max-md:hidden"
        />
      </div>
    </header>
  );
}
