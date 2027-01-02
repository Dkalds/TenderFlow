"use client";

import Link from "next/link";
import { Search, X } from "lucide-react";
import { cn, formatCurrency, formatNumber } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { PanelEmpty, PanelError } from "@/components/console/panel";
import { IndicadorOrden } from "@/components/ui/indicador-orden";
import { Pista } from "@/components/ui/pista";
import { CABECERA_COLUMNA } from "@/components/ui/table";
import { SeguirBoton } from "@/components/seguir-boton";
import { PAGE_SIZE, type EmpresaRow, type EmpresaSortKey } from "../_hooks/use-maestro";
import { Paginador } from "./paginador";

/** Rejilla compartida por la cabecera y las filas: una sola definición. */
const GRID =
  "grid grid-cols-[minmax(0,1fr)_96px_52px] sm:grid-cols-[minmax(0,1fr)_92px_44px_96px_52px] items-center gap-2 px-4";

/** En el móvil el NIF y el recuento ceden el sitio al nombre: los dos están en la ficha. */
const SOLO_ANCHO = "max-sm:hidden";

const COLUMNAS: { key: EmpresaSortKey; label: string; right?: boolean; clase?: string }[] = [
  { key: "nombre", label: "Empresa" },
  { key: "nif", label: "NIF", clase: SOLO_ANCHO },
  { key: "contratos", label: "Nº", right: true, clase: SOLO_ANCHO },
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
  const vacio = !loading && !error && rows.length === 0;
  return (
    // Sin filas no hay ficha al lado: la columna se queda con todo el ancho.
    <div
      className={cn(
        "border-divider flex flex-none flex-col",
        vacio || error ? "min-h-full w-full" : "w-full max-xl:border-b xl:w-[560px] xl:border-r",
      )}
    >
      {/* El buscador vive en la columna que busca. Estaba en la barra del
          espacio, encima de las dos vistas, así que seguía visible en la cola
          de revisión —donde no busca nada— y parecía global. */}
      <div className="border-divider flex flex-none items-center gap-2 border-b px-4 py-3">
        <div className="border-input bg-background focus-within:border-ring focus-within:ring-ring flex h-8 flex-1 items-center gap-2 rounded-md border px-2.5 transition-colors focus-within:ring-1">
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
      ) : vacio ? (
        <PanelEmpty
          size="pagina"
          title={search ? "Ninguna empresa coincide con la búsqueda" : "El maestro todavía no tiene empresas"}
          hint={
            search
              ? "Prueba con otro nombre, un alias o el NIF. Los adjudicatarios que aún no se han incorporado al maestro no salen aquí."
              : "Cada adjudicatario entra aquí cuando su nombre y su NIF se resuelven a una identidad única. Mientras tanto, Competidores los cuenta tal como vienen en el anuncio."
          }
          action={
            search ? (
              <Button type="button" onClick={() => onSearchChange("")}>
                Ver todas las empresas
              </Button>
            ) : (
              <Button asChild>
                <Link href="/competencia?vista=competidores">Ver los competidores</Link>
              </Button>
            )
          }
        />
      ) : (
        <>
          <div className="relative xl:min-h-0 xl:flex-1 xl:overflow-y-auto">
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
                      "group hover:text-foreground inline-flex h-5 items-center gap-1 whitespace-nowrap transition-colors",
                      // La flecha, por dentro: por fuera empujaba el rótulo y no quedaba sobre sus cifras.
                      columna.right && "w-full flex-row-reverse",
                      on && "text-foreground",
                      columna.clase,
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
                      {marcas && <span className="text-tf-micro text-muted-foreground flex-none">{marcas}</span>}
                    </button>
                    <span className={cn("text-tf-meta text-muted-foreground truncate font-mono", SOLO_ANCHO)}>
                      {row.nif_canonico ?? "—"}
                    </span>
                    <span className={cn("tf-tnum text-tf-body text-muted-foreground text-right", SOLO_ANCHO)}>
                      {formatNumber(row.n_adjudicaciones)}
                    </span>
                    <span className="tf-tnum text-tf-body text-foreground text-right font-medium">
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
            <Paginador page={page} porPagina={PAGE_SIZE} total={total} onPageChange={onPageChange} />
          )}
        </>
      )}
    </div>
  );
}
