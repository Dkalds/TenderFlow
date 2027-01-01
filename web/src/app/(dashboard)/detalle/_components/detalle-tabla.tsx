"use client";

import type { SortingState } from "@tanstack/react-table";
import { PanelEmpty, PanelError } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { IndicadorOrden } from "@/components/ui/indicador-orden";
import { Skeleton } from "@/components/ui/skeleton";
import { CABECERA_COLUMNA } from "@/components/ui/table";
import { cn } from "@/lib/utils";
import type { MergedRow } from "../_hooks/detalle-table-model";
import { ANCHO_MINIMO_TABLA, columnasDe, type DetalleColumna } from "./detalle-columnas";
import { DetalleFila } from "./detalle-fila";

/**
 * Cabecera con orden asc/desc/none y `aria-sort` por columna. La versal de
 * `CABECERA_COLUMNA` va en el `<button>`: el navegador pone `text-transform:
 * none` a los botones y no la heredan del `<th>`.
 */
function DetalleCabecera({
  columnas,
  sorting,
  allPageSelected,
  onToggleAllPage,
  onToggleSort,
}: {
  columnas: DetalleColumna[];
  sorting: SortingState;
  allPageSelected: boolean;
  onToggleAllPage: () => void;
  onToggleSort: (columnId: string) => void;
}) {
  return (
    // En móvil no hay columnas que rotular: el orden se elige en la barra
    // («Ordenar por») y cada fila es una tarjeta (`detalle-fila.tsx`). Lo que
    // la cabecera daba se reparte: el nombre de cada columna lo lleva su celda
    // para el lector (`RotuloMovil`), y «seleccionar todas» va en la barra de
    // selección (`detalle-seleccion.tsx`). No se deja la cabecera oculta solo a
    // la vista: sus botones de orden y su casilla serían paradas de foco
    // invisibles, y con la tabla en `display: block` cada navegador decide si
    // conserva la semántica de tabla (WebKit la ha perdido en otras versiones).
    <thead className="bg-card sticky top-0 z-10 max-md:hidden">
      <tr className="border-divider h-[30px] border-b">
        <th scope="col" className="px-1 pl-6 text-left">
          <Checkbox
            className="relative h-3.5 w-3.5 pointer-fine:after:absolute pointer-fine:after:-inset-1.5 pointer-fine:after:content-['']"
            aria-label="Seleccionar todas las filas de la página"
            checked={allPageSelected}
            onCheckedChange={onToggleAllPage}
          />
        </th>
        <th scope="col" aria-label="Novedad y seguimiento" />
        {/* Las dos primeras, la casilla y las marcas, no se ordenan. */}
        {columnas.slice(2).map((column) => {
          const active = sorting[0]?.id === column.key;
          const direction = active ? (sorting[0].desc ? "descending" : "ascending") : "none";
          return (
            <th
              key={column.key}
              scope="col"
              aria-sort={direction}
              className={cn(
                // El rótulo cae sobre el dato: el botón trae 4 px propios.
                column.key === "tecnologia" || column.key === "estado" ? "px-0" : "px-1",
                column.align === "right" ? "text-right" : "text-left",
                column.key === "score" && "pr-5",
              )}
            >
              <button
                type="button"
                onClick={() => onToggleSort(column.key)}
                className={cn(
                  CABECERA_COLUMNA,
                  "group hover:text-foreground inline-flex items-center gap-1 rounded-sm px-1 py-0.5 align-middle transition-colors",
                  // La flecha, hacia dentro: así el rótulo acaba donde acaba la cifra.
                  column.align === "right" && "flex-row-reverse",
                  active && "text-foreground",
                )}
              >
                {column.label}
                <IndicadorOrden direccion={active ? (sorting[0].desc ? "desc" : "asc") : null} />
              </button>
            </th>
          );
        })}
      </tr>
    </thead>
  );
}

/**
 * Lo que pinta el cuerpo de la tabla: uno de cuatro, nunca dos a la vez.
 *
 * - `vacia.conRecorte`: el texto y el botón cambian si además hay recorte por
 *   cierre.
 * - `filas.refrescando`: hay otra página o filtro en vuelo; las filas que se
 *   ven son las anteriores y se atenúan.
 */
export type EstadoTabla =
  | { tipo: "cargando" }
  | { tipo: "error"; error: unknown }
  | { tipo: "vacia"; conRecorte: boolean }
  | { tipo: "filas"; refrescando: boolean };

export function estadoDeTabla({
  isLoading,
  isFetching,
  error,
  hayFilas,
  conRecorte,
}: {
  isLoading: boolean;
  isFetching: boolean;
  error: unknown;
  hayFilas: boolean;
  conRecorte: boolean;
}): EstadoTabla {
  if (isLoading) return { tipo: "cargando" };
  if (error != null) return { tipo: "error", error };
  if (!hayFilas) return { tipo: "vacia", conRecorte };
  return { tipo: "filas", refrescando: isFetching };
}

export interface DetalleTablaProps {
  rows: MergedRow[];
  sorting: SortingState;
  allPageSelected: boolean;
  onToggleAllPage: () => void;
  onToggleSort: (columnId: string) => void;
  estado: EstadoTabla;
  onRetry: () => void;
  onLimpiar: () => void;
  detailId: string | null;
  cursor: number;
  rowSelection: Record<string, boolean>;
  ccaas: string[];
  tecnologias: string[];
  compact: boolean;
  /** La ficha está al lado y le quita ancho: la tabla se queda en tres columnas de dato. */
  conFicha?: boolean;
  onOpen: (index: number, id: string) => void;
  onToggleSelect: (id: string) => void;
  onToggleCcaa: (ccaa: string) => void;
  onToggleTecnologia: (tecnologia: string) => void;
  /** De quien sigue montado con la ficha completa abierta (`useScrollGuardado`): la tabla no. */
  cajaRef?: React.Ref<HTMLDivElement>;
}

/**
 * La tabla y sus tres estados: carga, fallo y sin resultados.
 *
 * Por debajo de `md` cada fila se pinta como tarjeta (`detalle-fila.tsx`), sin
 * perder la semántica de tabla para el lector de pantalla.
 */
export function DetalleTabla({ cajaRef, ...props }: DetalleTablaProps) {
  const { rows, estado, conFicha = false } = props;
  const haySeleccion = Object.values(props.rowSelection).some(Boolean);
  const columnas = columnasDe(conFicha);

  return (
    <div ref={cajaRef} className="bg-card relative min-h-0 flex-1 overflow-auto">
      <div
        // En móvil la barra de selección mide dos líneas y flota sobre las
        // últimas filas: el relleno deja desplazar la última tarjeta por encima.
        className={cn(!conFicha && ANCHO_MINIMO_TABLA, haySeleccion && "max-md:pb-32")}
      >
        <table className="w-full table-fixed border-collapse max-md:block">
          <colgroup className="max-md:hidden">
            {columnas.map((column) => (
              <col key={column.key} className={column.ancho} />
            ))}
          </colgroup>
          <DetalleCabecera
            columnas={columnas}
            sorting={props.sorting}
            allPageSelected={props.allPageSelected}
            onToggleAllPage={props.onToggleAllPage}
            onToggleSort={props.onToggleSort}
          />

          <tbody className="max-md:block">
            {estado.tipo === "cargando" &&
              Array.from({ length: 12 }, (_, index) => (
                <tr key={index} className="border-divider-subtle border-b max-md:block">
                  <td colSpan={columnas.length} className="px-4 py-1.5 max-md:block md:px-6">
                    <Skeleton className="h-6 w-full rounded-sm" />
                  </td>
                </tr>
              ))}
            {estado.tipo === "filas" &&
              rows.map((row, index) => (
                <DetalleFila
                  key={row.id_externo}
                  row={row}
                  index={index}
                  open={props.detailId === row.id_externo}
                  picked={Boolean(props.rowSelection[row.id_externo])}
                  isCursor={index === Math.min(props.cursor, rows.length - 1)}
                  ccaaOn={row.ccaa ? props.ccaas.includes(row.ccaa) : false}
                  tecOn={row.tecnologia ? props.tecnologias.includes(row.tecnologia) : false}
                  compact={props.compact}
                  conFicha={conFicha}
                  atenuada={estado.refrescando}
                  onOpen={props.onOpen}
                  onToggleSelect={props.onToggleSelect}
                  onToggleCcaa={props.onToggleCcaa}
                  onToggleTecnologia={props.onToggleTecnologia}
                />
              ))}
          </tbody>
        </table>

        {/* Los tres estados viven fuera de la `<table>`: una alerta dentro
            de una celda se anuncia como dato de la tabla, que es lo que no
            es. La cabecera de columnas se queda visible en los tres. */}
        {estado.tipo === "error" && (
          <PanelError
            title="No se pudo cargar la tabla"
            error={estado.error}
            onRetry={props.onRetry}
            className="mx-auto my-10 max-w-[560px]"
          />
        )}

        {estado.tipo === "vacia" && (
          <PanelEmpty
            className="py-20"
            title="Sin resultados"
            hint={
              estado.conRecorte
                ? "Ninguna licitación encaja con el ámbito actual ni con el recorte por fecha de cierre."
                : "Ninguna licitación encaja con el ámbito actual."
            }
            action={
              <Button type="button" variant="outline" size="sm" onClick={props.onLimpiar}>
                {estado.conRecorte ? "Limpiar ámbito y recorte" : "Limpiar ámbito"}
              </Button>
            }
          />
        )}
      </div>
    </div>
  );
}
