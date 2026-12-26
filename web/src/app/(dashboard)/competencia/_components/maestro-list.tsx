"use client";

import * as React from "react";
import { ChevronLeft, ChevronRight, Search, X } from "lucide-react";
import { cn, formatCurrency, formatNumber } from "@/lib/utils";
import { Skeleton } from "@/components/ui/skeleton";
import { PanelEmpty, PanelError } from "@/components/console/panel";
import { IndicadorOrden } from "@/components/ui/indicador-orden";
import { Pista } from "@/components/ui/pista";
import { CABECERA_COLUMNA } from "@/components/ui/table";
import { SeguirBoton } from "@/components/seguir-boton";
import { PAGE_SIZE, type EmpresaRow, type EmpresaSortKey } from "../_hooks/use-maestro";

/** Rejilla compartida por la cabecera y las filas: una sola definición. */
const GRID = "grid grid-cols-[minmax(0,1fr)_100px_52px_84px_36px] items-center gap-2 px-4";

const COLUMNAS: { key: EmpresaSortKey; label: string; right?: boolean }[] = [
  { key: "nombre", label: "Empresa" },
  { key: "nif", label: "NIF" },
  { key: "contratos", label: "Nº", right: true },
  { key: "importe", label: "Importe", right: true },
];

export interface MaestroListProps {
  search: string;
  onSearchChange: (value: string) => void;
  /** La búsqueda llegó en el enlace (`?q=`), no la ha escrito el usuario. */
  fromDeepLink: boolean;
  rows: EmpresaRow[];
  total: number;
  page: number;
  onPageChange: (page: number) => void;
  sortKey: EmpresaSortKey;
  sortDir: "asc" | "desc";
  onSort: (key: EmpresaSortKey) => void;
  selectedId: number | null;
  onSelect: (empresaId: number) => void;
  /**
   * Tras vigilar o dejar de vigilar desde la estrella, con el estado nuevo. El
   * cambio lo hace `SeguirBoton`; esto es sólo para que la pantalla avise.
   */
  onWatchToggled?: (ahoraVigila: boolean) => void;
  loading: boolean;
  /**
   * El fallo de la consulta, si lo hubo. Da el mensaje y el detalle técnico
   * (estado y ruta, plegados) de `PanelError`.
   */
  error?: unknown;
  onRetry: () => void;
}

export function MaestroList({
  search,
  onSearchChange,
  fromDeepLink,
  rows,
  total,
  page,
  onPageChange,
  sortKey,
  sortDir,
  onSort,
  selectedId,
  onSelect,
  onWatchToggled,
  loading,
  error,
  onRetry,
}: MaestroListProps) {
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const desde = total === 0 ? 0 : page * PAGE_SIZE + 1;
  const hasta = Math.min((page + 1) * PAGE_SIZE, total);

  return (
    <div className="border-divider flex w-[560px] flex-none flex-col border-r">
      {/* El buscador vive en la columna que busca. Estaba en la barra del
          espacio, encima de las dos vistas, así que seguía visible en la cola
          de revisión —donde no busca nada— y parecía global. */}
      <div className="border-divider flex flex-none items-center gap-2 border-b px-4 py-3">
        <div className="border-divider bg-background focus-within:border-ring focus-within:ring-ring flex h-8 flex-1 items-center gap-2 rounded-md border px-2.5 transition-colors focus-within:ring-1">
          <Search className="text-muted-foreground h-3.5 w-3.5 flex-none" aria-hidden="true" />
          <input
            data-search-input
            value={search}
            onChange={(event) => onSearchChange(event.target.value)}
            placeholder="Nombre, alias o NIF"
            aria-label="Buscar empresa"
            className="text-tf-body text-foreground placeholder:text-muted-foreground h-6 min-w-0 flex-1 border-0 bg-transparent focus-visible:outline-none!"
          />
          {fromDeepLink && (
            <Pista contenido="La búsqueda venía en el enlace con el que has llegado">
              <span className="bg-primary-selected text-tf-micro text-primary flex h-5 flex-none items-center rounded-sm px-1.5 font-medium">
                desde enlace
              </span>
            </Pista>
          )}
          {search && (
            <button
              type="button"
              onClick={() => onSearchChange("")}
              aria-label="Limpiar búsqueda"
              // Diana de 28 px con ratón y de 44 con el dedo, sin agrandar el aspa (WCAG 2.5.8).
              className="text-muted-foreground hover:text-foreground diana-tactil relative grid h-5 w-5 flex-none place-items-center rounded-sm transition-colors pointer-fine:after:absolute pointer-fine:after:-inset-1"
            >
              <X className="h-3 w-3" aria-hidden="true" />
            </button>
          )}
        </div>
      </div>

      {error ? (
        // Error por bloque: el maestro cae, pero la cola de revisión viene de
        // otra consulta y sigue siendo alcanzable desde el conmutador.
        <div className="p-4">
          <PanelError title="No se pudo cargar el maestro" error={error} onRetry={onRetry} />
        </div>
      ) : (
        <>
          <div className="relative min-h-0 flex-1 overflow-y-auto">
            <div className={cn(GRID, "border-divider bg-background sticky top-0 z-10 h-[34px] border-b")}>
              {COLUMNAS.map((columna) => {
                const on = columna.key === sortKey;
                // Sin `<table>` no hay `aria-sort`: el orden va en el nombre.
                const sentido = sortDir === "asc" ? "ascendente" : "descendente";
                return (
                  <button
                    key={columna.key}
                    type="button"
                    onClick={() => onSort(columna.key)}
                    aria-label={on ? `Ordenar por ${columna.label} (orden ${sentido})` : `Ordenar por ${columna.label}`}
                    className={cn(
                      CABECERA_COLUMNA,
                      "group inline-flex h-5 items-center gap-1 whitespace-nowrap transition-colors hover:text-foreground",
                      columna.right && "w-full justify-end",
                      on && "text-foreground",
                    )}
                  >
                    {columna.label}
                    <IndicadorOrden direccion={on ? sortDir : null} />
                  </button>
                );
              })}
              <span className={cn(CABECERA_COLUMNA, "text-right")}>Vigilar</span>
            </div>

            {loading ? (
              <div className="flex flex-col gap-2 px-4 py-2.5">
                {Array.from({ length: 8 }, (_, i) => (
                  <Skeleton key={i} className="h-8 w-full rounded-md" />
                ))}
              </div>
            ) : rows.length === 0 ? (
              <PanelEmpty
                title="Sin resultados"
                hint="Prueba con otro nombre, un alias o el NIF. Los adjudicatarios que aún no se han incorporado al maestro no salen aquí."
              />
            ) : (
              rows.map((row) => {
                const on = row.empresa_id === selectedId;
                // UTE y PYME en gris y sin cápsula: eran dos chips de color
                // (violeta y verde) que sólo existían en esta pantalla y
                // competían con la selección por la atención de la fila.
                const marcas = [row.es_ute ? "UTE" : null, row.es_pyme ? "PYME" : null].filter(Boolean).join(" · ");
                return (
                  <div
                    key={row.empresa_id}
                    className={cn(
                      GRID,
                      "border-divider-subtle h-10 border-b transition-colors",
                      on ? "bg-primary-selected" : "hover:bg-primary-hover",
                    )}
                  >
                    <button
                      type="button"
                      onClick={() => onSelect(row.empresa_id)}
                      aria-current={on ? "true" : undefined}
                      className="flex min-w-0 items-baseline gap-1.5 text-left"
                    >
                      <span
                        className={cn(
                          "text-tf-body min-w-0 truncate",
                          on ? "text-primary font-semibold" : "text-foreground font-medium",
                        )}
                      >
                        {row.nombre_canonico}
                      </span>
                      {marcas && (
                        <span className="text-tf-micro text-muted-foreground flex-none">{marcas}</span>
                      )}
                    </button>
                    <span className="text-tf-meta text-muted-foreground truncate font-mono">
                      {row.nif_canonico ?? "—"}
                    </span>
                    <span className="tf-tnum text-tf-meta text-muted-foreground text-right">
                      {formatNumber(row.n_adjudicaciones)}
                    </span>
                    <span className="tf-tnum text-tf-meta text-foreground text-right font-medium">
                      {formatCurrency(row.importe_total)}
                    </span>
                    {/* El control único de ADR-031 §C con la piel de siempre de
                        esta columna. Sin `title` y sin `Tooltip`: el
                        `aria-label` ya dice vigilar o dejar de vigilar, y un
                        Tooltip por fila repetiría lo mismo con un portal más
                        por fila. */}
                    <SeguirBoton
                      targetType="empresa"
                      targetId={String(row.empresa_id)}
                      variante="icono"
                      icono="estrella"
                      nombreAccesible={{ seguir: "Vigilar empresa", dejar: "Dejar de vigilar" }}
                      clases={{
                        base: "tf-pressable grid h-7 w-7 place-items-center justify-self-end rounded-md",
                        activo: "text-primary",
                        inactivo: "text-muted-foreground/60 hover:text-foreground",
                      }}
                      onAlternar={onWatchToggled}
                    />
                  </div>
                );
              })
            )}
          </div>

          {!loading && total > 0 && (
            <div className="border-divider flex flex-none items-center gap-2 border-t px-4 py-2.5">
              {/* El total es el del filtro, que manda la API.
                  Antes se listaban 14 de 1.284 sin forma de ver la 15.
                  `agruparSiempre` porque las tres cifras se leen como una
                  serie: sin él, «1284» al lado de «12» son dos formatos. */}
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
          )}
        </>
      )}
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
