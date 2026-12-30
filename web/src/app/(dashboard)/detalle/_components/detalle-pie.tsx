"use client";

import { ChevronLeft, ChevronRight, ChevronsLeft, ChevronsRight } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Kbd } from "@/components/ui/kbd";
import { Pista } from "@/components/ui/pista";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { cn, formatNumber } from "@/lib/utils";
import { SHORTCUTS } from "./detalle-columnas";

const EXPLICACION_ORDEN_LOCAL =
  "Solo título, importe y fecha se ordenan sobre todas las licitaciones; esta columna ordena las filas de la página que ves.";

const BOTON_PAGINA =
  "tf-pressable grid h-6.5 w-6.5 place-items-center rounded-md border border-divider text-tf-meta text-muted-foreground hover:text-foreground disabled:cursor-default disabled:opacity-35";

/** «Mostrando 26–50 de 1.204», o la raya mientras no hay página. */
export function lineaMostrando({
  hayDatos,
  pageIndex,
  pageSize,
  total,
}: {
  hayDatos: boolean;
  pageIndex: number;
  pageSize: number;
  total: number;
}): string {
  if (!hayDatos) return "—";
  return `Mostrando ${pageIndex * pageSize + 1}–${Math.min((pageIndex + 1) * pageSize, total)} de ${formatNumber(total)}`;
}

/**
 * Pie: qué tramo se está viendo, los atajos y la paginación completa.
 *
 * El aviso «orden sobre esta página» no es cosmético: cuando la columna activa
 * no la sabe ordenar el backend, lo que se ve ordenado son las 25 filas
 * cargadas y no el total. Sin ese chip la tabla prometería un orden global que
 * no tiene.
 */
export function DetallePie({
  showingLine,
  clientSorted,
  pageIndex,
  totalPages,
  pageWindow,
  canPrevious,
  canNext,
  canLast,
  onPageChange,
}: {
  showingLine: string;
  clientSorted: boolean;
  pageIndex: number;
  totalPages: number;
  pageWindow: number[];
  canPrevious: boolean;
  canNext: boolean;
  /**
   * «Última página». Con paginación por cursor sólo se llega a una página ya
   * alcanzada, así que no basta con `canNext`: por defecto, el mismo valor.
   */
  canLast?: boolean;
  onPageChange: (page: number) => void;
}) {
  return (
    // Mismo criterio que la barra de arriba: con cinco páginas en la ventana
    // la paginación no cabe a 375 px y se desplaza el pie, no el documento.
    <div
      className={cn(
        "border-divider bg-card flex h-11 flex-none [scrollbar-width:none] items-center gap-3 overflow-x-auto border-t px-4 md:px-6 [&::-webkit-scrollbar]:hidden",
        // Con el aviso, las flechas de página se salían de la pantalla del móvil: bajan a otra línea.
        clientSorted && "max-md:h-auto max-md:flex-wrap max-md:gap-y-1.5 max-md:py-2",
      )}
    >
      <span className="tf-tnum text-tf-micro text-muted-foreground">{showingLine}</span>
      {/* La explicación va también en `sr-only`: con el `title` de antes solo
          la veía quien pasaba el ratón, y es justo la advertencia que dice que
          el orden no cubre el catálogo entero. */}
      {clientSorted && (
        <Pista contenido={EXPLICACION_ORDEN_LOCAL}>
          <Badge variant="warning" size="sm">
            Orden sobre esta página
            <span className="sr-only">. {EXPLICACION_ORDEN_LOCAL}</span>
          </Badge>
        </Pista>
      )}
      <div className="flex-1" />
      {SHORTCUTS.map((shortcut) => (
        <span
          key={shortcut.key}
          className="text-tf-micro text-muted-foreground hidden items-center gap-1.5 xl:inline-flex"
        >
          <Kbd>{shortcut.key}</Kbd>
          {shortcut.label}
        </span>
      ))}
      <span className="bg-divider mx-0.5 hidden h-4.5 w-px xl:block" aria-hidden="true" />
      <nav aria-label="Paginación" className="ml-auto flex items-center gap-0.5">
        <Tooltip>
          <TooltipTrigger asChild>
            <button
              type="button"
              aria-label="Primera página"
              className={BOTON_PAGINA}
              onClick={() => onPageChange(0)}
              disabled={!canPrevious}
            >
              <ChevronsLeft className="h-3 w-3" aria-hidden="true" />
            </button>
          </TooltipTrigger>
          <TooltipContent>Primera página</TooltipContent>
        </Tooltip>
        <Tooltip>
          <TooltipTrigger asChild>
            <button
              type="button"
              aria-label="Página anterior"
              className={BOTON_PAGINA}
              onClick={() => onPageChange(pageIndex - 1)}
              disabled={!canPrevious}
            >
              <ChevronLeft className="h-3 w-3" aria-hidden="true" />
            </button>
          </TooltipTrigger>
          <TooltipContent>Anterior</TooltipContent>
        </Tooltip>
        {pageWindow.map((page) => (
          <button
            key={page}
            type="button"
            aria-current={page === pageIndex ? "page" : undefined}
            onClick={() => onPageChange(page)}
            className={cn(
              "tf-tnum tf-pressable text-tf-micro h-6.5 min-w-6.5 rounded-md border px-1",
              page === pageIndex
                ? "border-primary-line bg-primary-selected text-primary"
                : "border-divider text-muted-foreground hover:text-foreground",
            )}
          >
            {page + 1}
          </button>
        ))}
        <Tooltip>
          <TooltipTrigger asChild>
            <button
              type="button"
              aria-label="Página siguiente"
              className={BOTON_PAGINA}
              onClick={() => onPageChange(pageIndex + 1)}
              disabled={!canNext}
            >
              <ChevronRight className="h-3 w-3" aria-hidden="true" />
            </button>
          </TooltipTrigger>
          <TooltipContent>Siguiente</TooltipContent>
        </Tooltip>
        <Tooltip>
          <TooltipTrigger asChild>
            <button
              type="button"
              aria-label="Última página"
              className={BOTON_PAGINA}
              onClick={() => onPageChange(totalPages - 1)}
              disabled={!(canLast ?? canNext)}
            >
              <ChevronsRight className="h-3 w-3" aria-hidden="true" />
            </button>
          </TooltipTrigger>
          <TooltipContent>Última página</TooltipContent>
        </Tooltip>
      </nav>
    </div>
  );
}
