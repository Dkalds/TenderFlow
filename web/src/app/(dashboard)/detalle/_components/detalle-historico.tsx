"use client";

import { useCallback, useEffect } from "react";
import { useActiveOrganizationId } from "@/hooks/use-organization";
import { useDensity } from "@/lib/density";
import { useFilters } from "@/lib/filters";
import { toggleValue } from "@/lib/chart-interaction";
import { DetalleBarra } from "./detalle-barra";
import { DetalleEspacio } from "./detalle-espacio";
import { DetallePie, lineaMostrando } from "./detalle-pie";
import { DetalleTabla, estadoDeTabla } from "./detalle-tabla";
import { useBusquedaListado } from "../_hooks/use-busqueda-listado";
import { useDetalleFavoritos } from "../_hooks/use-detalle-favoritos";
import { useDetalleQueries } from "../_hooks/use-detalle-queries";
import { useDetalleRows, useDetalleTableState } from "../_hooks/use-detalle-table";
import { useDetalleTeclado } from "../_hooks/use-detalle-teclado";
import { useFichaAbierta } from "../_hooks/use-ficha-abierta";
import { useFichaEnPantalla } from "../_hooks/use-ficha-en-pantalla";
import { useFiltrosDelListado } from "../_hooks/use-filtros-listado";
import { useScrollGuardado } from "../_hooks/use-scroll-guardado";

/**
 * El histórico de Licitaciones: todo lo publicado, cerradas incluidas, con los filtros
 * del ámbito. Son más de cien mil, así que filtra, ordena y pagina el servidor, y la
 * tabla enseña una página. La lista de lo que está en plazo es `EnPlazoView`.
 *
 * Con el inspector al lado la tabla se queda en título, importe con plazo y score
 * (`columnasDe`). El estado y las consultas viven en `_hooks/`, cada bloque de UI en
 * `_components/`, y la ficha con su sitio, en `DetalleEspacio`.
 */
export function DetalleHistorico() {
  const { q, ccaas, setCcaas, tecnologias, setTecnologias, resetFilters } = useFilters();
  const toggleCcaa = useCallback((ccaa: string) => setCcaas(toggleValue(ccaa, ccaas)), [ccaas, setCcaas]);
  const toggleTecnologia = useCallback(
    (tec: string) => setTecnologias(toggleValue(tec, tecnologias)),
    [tecnologias, setTecnologias],
  );

  // Ámbito global, recorte por ventana de cierre y etiqueta: lo mismo que pide
  // el prefetch en servidor (`_lib/prefetch.ts`).
  const { cierre, etiqueta, queryFilters } = useFiltrosDelListado();

  const tabla = useDetalleTableState({ filterParams: queryFilters, q });
  const { sorting, setSorting, pagination, setPagination, rowSelection, setRowSelection } = tabla;

  const pantalla = useFichaEnPantalla();
  const { detailId, openDetail, ficha } = pantalla;
  const { compact, toggleCompact } = useDensity();
  const cajaRef = useScrollGuardado();
  const favoritos = useDetalleFavoritos();
  const organizationId = useActiveOrganizationId();

  const queries = useDetalleQueries({ queryParams: tabla.queryParams });
  useBusquedaListado(queryFilters, queries.data, queries.isFetching);

  // Cursor de la siguiente, aprendido de ésta (nunca del `placeholderData` de la anterior).
  const { registrarSiguiente } = tabla;
  const siguienteCursor = queries.isPlaceholderData ? undefined : queries.data?.next_cursor;
  useEffect(
    () => registrarSiguiente(pagination.pageIndex, siguienteCursor),
    [registrarSiguiente, pagination.pageIndex, siguienteCursor],
  );

  // Orden en cliente sólo para columnas que el backend no ordena (`clientSorted`):
  // es sobre la página cargada, no sobre el total, y el pie lo dice.
  const filas = useDetalleRows({
    items: queries.data?.items,
    total: queries.data?.total,
    scoring: queries.scoring,
    lastViewed: favoritos.lastViewed,
    activeSort: tabla.activeSort,
    pagination,
    rowSelection,
    alcanzables: tabla.alcanzables,
    setRowSelection,
    organizationId,
  });
  const { mergedRows, totalPages, selectedItems } = filas;
  const total = queries.data?.total ?? 0;

  const { cursor, setCursor } = useDetalleTeclado({
    mergedRows,
    detailId,
    showComparator: pantalla.comparando,
    closeComparator: pantalla.dejarDeComparar,
    closeDetail: ficha.activa ? pantalla.volver : pantalla.closeDetail,
    openDetail,
    toggleFavorite: favoritos.toggleFavorite,
    fichaCompleta: ficha.activa,
  });

  const abierta = useFichaAbierta(detailId, {
    errorEnLinea: ficha.activa,
    enPagina: queries.data?.items.some((fila) => fila.id_externo === detailId) ? filas.scoreMap : null,
    signals: queries.scoring?.signals,
    esperar: queries.isLoading,
  });
  const estadoTabla = estadoDeTabla({
    ...queries,
    hayFilas: mergedRows.length > 0,
    conRecorte: Boolean(cierre.label),
  });

  const showingLine = lineaMostrando({ hayDatos: Boolean(queries.data), ...pagination, total });
  const irA = (indice: number, id: string) => {
    setCursor(indice);
    openDetail(id);
  };

  return (
    <DetalleEspacio
      pantalla={pantalla}
      licitacion={abierta.licitacion}
      error={abierta.error}
      onReintentar={abierta.reintentar}
      filas={mergedRows}
      onIr={irA}
      seleccionadas={selectedItems}
      todasMarcadas={filas.allPageSelected}
      onAlternarTodas={filas.toggleAllPage}
      onExportar={() => void import("./detalle-seleccion").then((modulo) => modulo.descargarSeleccion(selectedItems))}
      onSeguir={favoritos.seguirVarias}
      onLimpiar={() => setRowSelection({})}
    >
      <section className="border-divider flex min-w-0 flex-1 flex-col border-r">
        <DetalleBarra
          cierreLabel={cierre.label}
          onClearCierre={() => {
            cierre.clear();
            // Volver a la primera página: «página 7» de un recorte que ya no
            // existe apunta a un tramo distinto del listado ensanchado.
            setPagination((current) => ({ ...current, pageIndex: 0 }));
          }}
          orden={sorting[0] ?? null}
          onOrdenar={(orden) => setSorting(orden ? [orden] : [])}
          etiqueta={etiqueta}
          compact={compact}
          onCompactChange={(next) => {
            if (compact !== next) toggleCompact();
          }}
        />

        <DetalleTabla
          cajaRef={cajaRef}
          rows={mergedRows}
          sorting={sorting}
          allPageSelected={filas.allPageSelected}
          onToggleAllPage={filas.toggleAllPage}
          onToggleSort={tabla.toggleSort}
          estado={estadoTabla}
          onRetry={() => void queries.refetch()}
          onLimpiar={() => {
            resetFilters();
            // El recorte por cierre también: si sólo se limpiara el ámbito, el
            // botón dejaría la pantalla igual de vacía y sin nada más que pulsar.
            cierre.clear();
          }}
          detailId={detailId}
          cursor={cursor}
          rowSelection={rowSelection}
          ccaas={ccaas}
          tecnologias={tecnologias}
          compact={compact}
          // Por la fila abierta y no solo por su dato: el juego de columnas no cambia mientras carga
          // la siguiente. Con dato y error a la vez (falló el refresco) el inspector sigue abierto.
          conFicha={pantalla.modo === "anclado" && detailId != null && (abierta.licitacion != null || !abierta.error)}
          onOpen={irA}
          onToggleSelect={tabla.toggleRow}
          onToggleCcaa={toggleCcaa}
          onToggleTecnologia={toggleTecnologia}
        />

        <DetallePie
          showingLine={showingLine}
          clientSorted={tabla.clientSorted}
          pageIndex={pagination.pageIndex}
          totalPages={totalPages}
          pageWindow={filas.pageWindow}
          canPrevious={pagination.pageIndex > 0}
          canNext={pagination.pageIndex + 1 < tabla.alcanzables}
          canLast={totalPages - 1 < tabla.alcanzables && pagination.pageIndex < totalPages - 1}
          onPageChange={tabla.irAPagina}
        />
      </section>
    </DetalleEspacio>
  );
}
