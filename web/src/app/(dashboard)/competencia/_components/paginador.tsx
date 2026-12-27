import * as React from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { cn, formatNumber } from "@/lib/utils";

/** Pie de una lista paginada por el servidor: qué filas se ven, de cuántas, y cómo pasar. */
export function Paginador({
  page,
  porPagina,
  total,
  onPageChange,
}: {
  page: number;
  porPagina: number;
  /** El del filtro, que manda la API; no las filas que caben en la página. */
  total: number;
  onPageChange: (page: number) => void;
}) {
  const pages = Math.max(1, Math.ceil(total / porPagina));
  const desde = total === 0 ? 0 : page * porPagina + 1;
  const hasta = Math.min((page + 1) * porPagina, total);
  return (
    <div className="border-divider flex flex-none flex-wrap items-center gap-2 border-t px-4 py-2.5">
      {/* `agruparSiempre` porque las tres cifras se leen como una serie: sin él,
          «1284» al lado de «12» son dos formatos. */}
      <span className="tf-tnum text-tf-meta text-muted-foreground">
        Mostrando {formatNumber(desde)}–{formatNumber(hasta)} de{" "}
        {formatNumber(total, "es-ES", { agruparSiempre: true })}
      </span>
      <div className="flex-1" />
      <PageButton onClick={() => onPageChange(page - 1)} disabled={page === 0} label="Página anterior">
        <ChevronLeft className="h-3.5 w-3.5" aria-hidden="true" />
      </PageButton>
      {ventanaDePaginas(page, pages).map((n) => (
        <button
          key={n}
          type="button"
          onClick={() => onPageChange(n)}
          aria-current={n === page ? "page" : undefined}
          className={cn(
            "tf-pressable tf-tnum text-tf-meta h-6.5 min-w-6.5 rounded-md border px-1.5",
            n === page
              ? "border-primary-line bg-primary-selected text-primary"
              : "text-muted-foreground hover:text-foreground border-transparent",
          )}
        >
          {n + 1}
        </button>
      ))}
      <PageButton onClick={() => onPageChange(page + 1)} disabled={page >= pages - 1} label="Página siguiente">
        <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
      </PageButton>
    </div>
  );
}

function PageButton({
  onClick,
  disabled,
  label,
  children,
}: {
  onClick: () => void;
  disabled: boolean;
  label: string;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      aria-label={label}
      className="tf-pressable border-divider text-muted-foreground hover:text-foreground disabled:border-divider-subtle disabled:text-muted-foreground/40 disabled:hover:text-muted-foreground/40 grid h-6.5 w-6.5 place-items-center rounded-md border"
    >
      {children}
    </button>
  );
}

/**
 * Hasta siete números alrededor de la página actual.
 *
 * Con 1.284 empresas y 12 por página hay 107 páginas: pintarlas todas llena la
 * barra de números que nadie pulsa y empuja el contador fuera de la vista.
 */
export function ventanaDePaginas(page: number, pages: number, ancho = 7): number[] {
  if (pages <= ancho) return Array.from({ length: pages }, (_, i) => i);
  const mitad = Math.floor(ancho / 2);
  const inicio = Math.min(Math.max(0, page - mitad), pages - ancho);
  return Array.from({ length: ancho }, (_, i) => inicio + i);
}
