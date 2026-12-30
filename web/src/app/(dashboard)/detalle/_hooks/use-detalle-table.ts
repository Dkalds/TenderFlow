"use client";

import { useCallback, useMemo, useState } from "react";
import type { PaginationState, RowSelectionState, SortingState } from "@tanstack/react-table";
import type { LicitacionSummary } from "@/lib/api-types";
import { ordenInicial } from "../_lib/cierre";
import {
  PAGE_SIZE,
  type MergedRow,
  type ScoringItem,
  type ScoringResponse,
  buildQueryParams,
  buildScoreMap,
  isClientSorted,
  mergeRows,
  nextSorting,
  pageWindowFor,
  toggleAllPageSelection,
  toggleRowSelection,
  totalPagesFor,
} from "./detalle-table-model";

/**
 * Estado de la tabla de Detalle: los dos hooks que le añaden React al modelo
 * puro de `detalle-table-model.ts`.
 *
 * La página sigue siendo la dueña de las queries: estos hooks no llaman a la
 * red, reciben lo ya descargado.
 */

export interface DetalleTableState {
  sorting: SortingState;
  setSorting: React.Dispatch<React.SetStateAction<SortingState>>;
  pagination: PaginationState;
  setPagination: React.Dispatch<React.SetStateAction<PaginationState>>;
  rowSelection: RowSelectionState;
  setRowSelection: React.Dispatch<React.SetStateAction<RowSelectionState>>;
  queryParams: Record<string, string>;
  /** Páginas con cursor conocido: las ya vistas más, si la hay, la siguiente. */
  alcanzables: number;
  /** Apunta el cursor de la página siguiente a `pageIndex` al leerla. */
  registrarSiguiente: (pageIndex: number, siguiente: string | null | undefined) => void;
  /** Cambia de página sólo si su cursor ya se conoce. */
  irAPagina: (pageIndex: number) => void;
  activeSort?: SortingState[number];
  clientSorted: boolean;
  toggleSort: (columnId: string) => void;
  toggleRow: (id: string) => void;
}

/**
 * Estado de la tabla (orden, página, selección) y los parámetros de consulta que
 * se derivan de él.
 *
 * `q` entra como dependencia porque cambiar la búsqueda global vuelve a la
 * primera página: «página 7 de otro criterio» no significa nada.
 */
export function useDetalleTableState({
  filterParams,
  q,
}: {
  filterParams: Record<string, string>;
  q: string;
}): DetalleTableState {
  // `null` mientras no se elige orden: así el de partida cae solo al quitar el recorte.
  const [elegido, setElegido] = useState<SortingState | null>(null);
  const inicial = ordenInicial(filterParams);
  const sorting = elegido ?? inicial;
  const setSorting = useCallback<DetalleTableState["setSorting"]>(
    (siguiente) => setElegido((actual) => (typeof siguiente === "function" ? siguiente(actual ?? inicial) : siguiente)),
    [inicial],
  );
  const [pagination, setPagination] = useState<PaginationState>({
    pageIndex: 0,
    pageSize: PAGE_SIZE,
  });
  const [rowSelection, setRowSelection] = useState<RowSelectionState>({});

  // Al cambiar la búsqueda global se vuelve a la primera página: «página 7 de
  // otro criterio» no significa nada. El ajuste va durante el render y no en un
  // efecto —el patrón que React documenta para derivar estado de una prop—, así
  // que React descarta este render y repite con `pageIndex: 0` antes de commit,
  // en vez de pintar y luego corregir.
  const [prevQ, setPrevQ] = useState(q);
  if (q !== prevQ) {
    setPrevQ(q);
    if (pagination.pageIndex !== 0) setPagination({ ...pagination, pageIndex: 0 });
  }

  // Paginación por cursor (RFC 2026-09-06): `cursores[i]` es el cursor que
  // pide la página `i` (`null` para la primera). Se aprenden al leer cada
  // página (`registrarSiguiente`), así que se puede volver a cualquiera ya
  // vista o avanzar una, pero no saltar a la 40 sin pasar por la 39.
  const [cursores, setCursores] = useState<(string | null)[]>([null]);

  // Un cursor sólo vale para el orden y los filtros con los que se emitió:
  // cualquier cambio de los dos (o del tamaño de página) vuelve a la primera
  // y olvida los aprendidos. Mismo patrón de ajuste durante el render que el
  // de `q`, por la misma razón.
  const claveListado = JSON.stringify([filterParams, sorting, pagination.pageSize]);
  const [prevClave, setPrevClave] = useState(claveListado);
  if (claveListado !== prevClave) {
    setPrevClave(claveListado);
    setCursores([null]);
    if (pagination.pageIndex !== 0) setPagination({ ...pagination, pageIndex: 0 });
  }

  const cursor = cursores[pagination.pageIndex] ?? null;
  const queryParams = useMemo(
    () => buildQueryParams({ filterParams, pagination, sorting, cursor }),
    [filterParams, pagination, sorting, cursor],
  );

  const registrarSiguiente = useCallback(
    (pageIndex: number, siguiente: string | null | undefined) =>
      setCursores((actuales) => (siguiente && actuales.length === pageIndex + 1 ? [...actuales, siguiente] : actuales)),
    [],
  );

  const alcanzables = cursores.length;
  const irAPagina = useCallback(
    (pageIndex: number) => {
      if (pageIndex < 0 || pageIndex >= alcanzables) return;
      setPagination((actual) => ({ ...actual, pageIndex }));
    },
    [alcanzables],
  );

  const toggleSort = useCallback(
    (columnId: string) => setSorting((current) => nextSorting(current, columnId)),
    [setSorting],
  );

  const toggleRow = useCallback((id: string) => setRowSelection((current) => toggleRowSelection(current, id)), []);

  return {
    sorting,
    setSorting,
    pagination,
    setPagination,
    rowSelection,
    setRowSelection,
    queryParams,
    alcanzables,
    registrarSiguiente,
    irAPagina,
    activeSort: sorting[0],
    clientSorted: isClientSorted(sorting),
    toggleSort,
    toggleRow,
  };
}

export interface DetalleRows {
  scoreMap: Map<string, ScoringItem>;
  mergedRows: MergedRow[];
  totalPages: number;
  pageWindow: number[];
  selectedItems: MergedRow[];
  allPageSelected: boolean;
  toggleAllPage: () => void;
}

/** Compara si dos snapshots de una misma fila seleccionada conservan los mismos datos visibles. */
function mismaFilaSeleccionada(a: MergedRow, b: MergedRow): boolean {
  return (
    a === b ||
    (a.id_externo === b.id_externo &&
      a.score === b.score &&
      a.band === b.band &&
      a.desglose === b.desglose &&
      a.titulo === b.titulo &&
      a.importe === b.importe &&
      a.estado === b.estado &&
      a.fecha_limite === b.fecha_limite &&
      a.isNew === b.isNew)
  );
}

/** Derivaciones sobre la página descargada: scoring, orden cliente, selección. */
export function useDetalleRows({
  items,
  total,
  scoring,
  lastViewed,
  activeSort,
  pagination,
  rowSelection,
  alcanzables,
  setRowSelection,
  organizationId,
}: {
  items: LicitacionSummary[] | undefined;
  total: number | null | undefined;
  scoring: ScoringResponse | undefined | null;
  lastViewed: number;
  activeSort?: SortingState[number];
  pagination: PaginationState;
  rowSelection: RowSelectionState;
  /** Páginas con cursor conocido (ver `useDetalleTableState`); sin él, todas. */
  alcanzables?: number;
  setRowSelection: React.Dispatch<React.SetStateAction<RowSelectionState>>;
  /** Organización activa; al cambiar, los scores cacheados de otras páginas se limpian. */
  organizationId?: number | null;
}): DetalleRows {
  const scoreMap = useMemo(() => buildScoreMap(scoring), [scoring]);

  const mergedRows = useMemo(
    () => mergeRows({ items: items ?? [], scoreMap, lastViewed, activeSort }),
    [items, scoreMap, lastViewed, activeSort],
  );

  const totalPages = totalPagesFor(total ?? 0, pagination.pageSize);
  const pageWindow = useMemo(
    () => pageWindowFor(pagination.pageIndex, totalPages, alcanzables ?? totalPages),
    [pagination.pageIndex, totalPages, alcanzables],
  );

  const selectedIds = useMemo(() => Object.keys(rowSelection).filter((key) => rowSelection[key]), [rowSelection]);
  // Caché acumulada de las filas seleccionadas entre páginas: al paginar,
  // `mergedRows` ya no incluye las de páginas anteriores, pero siguen marcadas
  // en `rowSelection` y hacen falta completas para comparar y exportar.
  const [seleccionadasPorId, setSeleccionadasPorId] = useState<Record<string, MergedRow>>({});
  const [prevOrgId, setPrevOrgId] = useState<number | null | undefined>(organizationId);
  const cambioOrganizacion = prevOrgId !== undefined && organizationId !== prevOrgId;
  if (organizationId !== prevOrgId) setPrevOrgId(organizationId);
  const seleccionSiguiente = useMemo(() => {
    if (selectedIds.length === 0) {
      return Object.keys(seleccionadasPorId).length === 0 ? seleccionadasPorId : {};
    }
    const seleccionSet = new Set(selectedIds);
    let cambio = false;
    const next: Record<string, MergedRow> = {};
    for (const [id, fila] of Object.entries(seleccionadasPorId)) {
      if (!seleccionSet.has(id)) {
        cambio = true;
      } else if (
        cambioOrganizacion &&
        (fila.score !== undefined || fila.band !== undefined || fila.desglose !== undefined)
      ) {
        // Al cambiar de organización, una fila fuera de página no arrastra el score anterior.
        next[id] = { ...fila, score: undefined, band: undefined, desglose: undefined };
        cambio = true;
      } else {
        next[id] = fila;
      }
    }
    for (const row of mergedRows) {
      if (!seleccionSet.has(row.id_externo)) continue;
      const existente = next[row.id_externo];
      if (!existente || !mismaFilaSeleccionada(existente, row)) {
        next[row.id_externo] = row;
        cambio = true;
      }
    }
    return cambio ? next : seleccionadasPorId;
  }, [selectedIds, mergedRows, seleccionadasPorId, cambioOrganizacion]);

  if (seleccionSiguiente !== seleccionadasPorId) {
    setSeleccionadasPorId(seleccionSiguiente);
  }

  const selectedItems = useMemo(
    () => selectedIds.map((id) => seleccionSiguiente[id]).filter((row): row is MergedRow => row !== undefined),
    [selectedIds, seleccionSiguiente],
  );
  const allPageSelected = mergedRows.length > 0 && mergedRows.every((row) => rowSelection[row.id_externo]);

  const toggleAllPage = useCallback(
    () => setRowSelection((current) => toggleAllPageSelection(current, mergedRows, allPageSelected)),
    [mergedRows, allPageSelected, setRowSelection],
  );

  return {
    scoreMap,
    mergedRows,
    totalPages,
    pageWindow,
    selectedItems,
    allPageSelected,
    toggleAllPage,
  };
}
