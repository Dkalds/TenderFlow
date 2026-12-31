"use client";

import * as React from "react";
import {
  columnVisibilityFeature,
  createSortedRowModel,
  flexRender,
  rowSortingFeature,
  sortFns,
  tableFeatures,
  useTable,
  type ColumnDef,
  type RowData,
  type SortingState,
} from "@tanstack/react-table";
import { IndicadorOrden } from "@/components/ui/indicador-orden";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { cn, formatNumber } from "@/lib/utils";
import { useAnnounceOnChange } from "@/components/live-region";

/**
 * Features de v9 que usa esta tabla: ordenación en cliente y nada más.
 *
 * En v8 cada feature venía incluida de serie; v9 obliga a registrarlas y a
 * declarar el row model de cada una en su slot. El tipo `DataTableFeatures`
 * (abajo) se exporta porque `ColumnDef` lleva `TFeatures` como primer
 * parámetro.
 */
const dataTableFeatures = tableFeatures({
  rowSortingFeature,
  // `row.getVisibleCells()` vive en esta feature: sin registrarla el método no
  // existe (v9 no trae nada de serie) y el fallo sale como error de tipos en
  // el render, no como una tabla vacía.
  columnVisibilityFeature,
  sortedRowModel: createSortedRowModel(),
  // Ninguna columna declara `sortFn`, así que todas resuelven por
  // autodetección; el registro completo garantiza que la clave que elija
  // `getAutoSortFn` (basic/text/datetime/alphanumeric) esté disponible.
  sortFns,
});

export type DataTableFeatures = typeof dataTableFeatures;

/** `ColumnDef` ya ligado a las features de esta tabla. */
export type DataTableColumnDef<TData extends RowData, TValue = unknown> = ColumnDef<DataTableFeatures, TData, TValue>;

interface DataTableProps<TData extends RowData, TValue> {
  columns: DataTableColumnDef<TData, TValue>[];
  data: TData[];
  initialSorting?: SortingState;
  emptyMessage?: string;
  /**
   * Cómo nombrar las filas al anunciar el recuento ("licitaciones", "empresas").
   * Con `null` la tabla no anuncia: útil cuando la página ya anuncia su propio
   * recuento y dos mensajes se pisarían.
   */
  rowNoun?: string | null;
  /**
   * Lo que se despliega bajo una fila; `null` si está plegada. Cuál lo está y el
   * botón que la abre (con su `aria-expanded`) son de quien usa la tabla.
   */
  renderDetail?: (row: TData) => React.ReactNode;
}

export function DataTable<TData extends RowData, TValue>({
  columns,
  data,
  initialSorting = [],
  emptyMessage = "Sin datos disponibles",
  rowNoun = "resultados",
  renderDetail,
}: DataTableProps<TData, TValue>) {
  const [sorting, setSorting] = React.useState<SortingState>(initialSorting);

  // El salto de 4.000 filas a 12 tras filtrar era invisible sin lector: la tabla
  // se redibujaba en silencio. Sólo se anuncia el cambio, no el montaje.
  useAnnounceOnChange(
    rowNoun === null ? null : data.length === 0 ? emptyMessage : `${formatNumber(data.length)} ${rowNoun}`,
  );

  const table = useTable({
    features: dataTableFeatures,
    data,
    // `useTable` tipa la lista como `ColumnDef<..., TData, unknown>[]` y
    // `ColumnDef` es invariante en `TValue`, así que un array con un `TValue`
    // concreto no es asignable aunque en runtime sea el mismo objeto. En v8
    // colaba por varianza. Se conserva `TValue` en la prop pública —es lo que
    // le da tipo al `getValue()` de cada celda— y se ensancha sólo aquí.
    columns: columns as DataTableColumnDef<TData>[],
    state: { sorting },
    onSortingChange: setSorting,
  });

  return (
    <div>
      <Table>
        <TableHeader>
          {table.getHeaderGroups().map((headerGroup) => (
            <TableRow key={headerGroup.id}>
              {headerGroup.headers.map((header) => {
                const canSort = header.column.getCanSort();
                const sorted = header.column.getIsSorted();
                return (
                  <TableHead
                    key={header.id}
                    aria-sort={
                      sorted === "asc" ? "ascending" : sorted === "desc" ? "descending" : canSort ? "none" : undefined
                    }
                    className={cn(
                      canSort && "group hover:text-foreground cursor-pointer transition-colors select-none",
                    )}
                    onClick={header.column.getToggleSortingHandler()}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        header.column.getToggleSortingHandler()?.(e);
                      }
                    }}
                    tabIndex={canSort ? 0 : undefined}
                  >
                    {header.isPlaceholder ? null : (
                      <span className="inline-flex items-center gap-1">
                        {flexRender(header.column.columnDef.header, header.getContext())}
                        {canSort && <IndicadorOrden direccion={sorted} />}
                      </span>
                    )}
                  </TableHead>
                );
              })}
            </TableRow>
          ))}
        </TableHeader>
        <TableBody>
          {table.getRowModel().rows.length > 0 ? (
            table.getRowModel().rows.map((row) => {
              const detalle = renderDetail?.(row.original);
              return (
                <React.Fragment key={row.id}>
                  <TableRow>
                    {row.getVisibleCells().map((cell) => (
                      <TableCell key={cell.id}>{flexRender(cell.column.columnDef.cell, cell.getContext())}</TableCell>
                    ))}
                  </TableRow>
                  {detalle && (
                    <TableRow className="hover:bg-transparent">
                      <TableCell colSpan={columns.length}>{detalle}</TableCell>
                    </TableRow>
                  )}
                </React.Fragment>
              );
            })
          ) : (
            <TableRow>
              <TableCell colSpan={columns.length} className="text-tf-meta text-muted-foreground py-8 text-center">
                {emptyMessage}
              </TableCell>
            </TableRow>
          )}
        </TableBody>
      </Table>
    </div>
  );
}
