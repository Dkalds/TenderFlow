"use client";

import { type PlazoVisual, tonoPlazo } from "@/components/pursuits/pursuit-presenters";
import { Pista } from "@/components/ui/pista";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { useMetaFilters } from "@/hooks/use-meta-filters";
import { resolverCodigo } from "@/lib/procedimientos";
import { nombreTecnologia } from "@/lib/tecnologias";
import { cn } from "@/lib/utils";
import type { MergedRow } from "../_hooks/detalle-table-model";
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

/**
 * F1.7 — procedimiento legible, con la tramitación y la definición en la
 * `Pista`. Sin `?` por fila: serían veinticinco paradas de tabulación más
 * dentro de filas que ya son focusables; la definición entera está en la
 * ficha. Un código sin catalogar se ve tal cual, con su aviso en el texto.
 */
export function Procedimiento({
  procedimiento,
  tramitacion,
}: {
  procedimiento: string | null | undefined;
  tramitacion: string | null | undefined;
}) {
  const { data: meta } = useMetaFilters();
  const proc = resolverCodigo(meta, "procedimiento", procedimiento);
  const tram = resolverCodigo(meta, "tramitacion", tramitacion);
  if (!proc) return null;
  const texto = proc.catalogado ? proc.etiqueta : `${proc.codigo} (código no catalogado)`;
  const pista = [
    proc.descripcion,
    tram ? `Tramitación: ${tram.catalogado ? tram.etiqueta : `${tram.codigo} (no catalogada)`}` : null,
  ]
    .filter(Boolean)
    .join(" · ");
  return (
    <Pista contenido={pista || null}>
      {/* En la tarjeta comparte línea con el órgano, que es lo que se busca: se recorta antes que él. */}
      <span className="flex-none max-md:max-w-[30%] max-md:truncate">{texto}</span>
    </Pista>
  );
}

/** Los días que quedan. Junto a la fecha en una línea (`corto` y la tarjeta del móvil), la frase entera no cabe. */
export function DiasPlazo({ plazo, corto, className }: { plazo: PlazoVisual; corto: boolean; className?: string }) {
  return (
    <span className={cn("text-tf-meta font-medium", tonoPlazo(plazo, "text-muted-foreground"), className)}>
      {plazo.banda !== "pasado" && plazo.dias > 0 ? (
        <>
          {plazo.dias} d<span className={corto ? "sr-only" : "max-md:sr-only"}> para cierre</span>
        </>
      ) : (
        plazo.texto
      )}
    </span>
  );
}

/** La tecnología de la fila: filtro si está en el diccionario; si no, la estimada, sin filtro. */
export function Tecnologia({
  row,
  activo,
  onToggle,
}: {
  row: MergedRow;
  activo: boolean;
  onToggle: (tecnologia: string) => void;
}) {
  if (row.tecnologia) {
    return (
      <FiltroCruzado
        valor={row.tecnologia}
        texto={nombreTecnologia(row.tecnologia)}
        activo={activo}
        onToggle={onToggle}
        className={cn(
          "text-tf-micro block max-w-full truncate rounded-md border px-1.5 py-0.5 text-left font-medium transition-colors",
          // Diana de 24 px en la tarjeta sin que la fila crezca (WCAG 2.5.8).
          "max-md:-my-0.5 max-md:py-1",
          // Los tonos del chip pulsable de la casa: gris en reposo, tinte al filtrar.
          activo
            ? "border-primary-line bg-primary-selected text-foreground"
            : "border-divider text-muted-foreground hover:text-foreground",
        )}
      />
    );
  }
  if (!row.ml_tech_principal) return <span className="text-muted-foreground">—</span>;
  // Sin término del diccionario, la etiqueta del clasificador. No es filtro
  // cruzado: el filtro de tecnología busca en el diccionario y con ella
  // devolvería cero filas. El borde discontinuo la distingue.
  return (
    <Pista contenido="Tecnología estimada">
      <span className="border-input text-tf-micro text-muted-foreground block w-fit max-w-full truncate rounded-md border border-dashed px-1.5 py-0.5 font-medium">
        {nombreTecnologia(row.ml_tech_principal)}
        <span className="sr-only"> (estimada)</span>
      </span>
    </Pista>
  );
}
