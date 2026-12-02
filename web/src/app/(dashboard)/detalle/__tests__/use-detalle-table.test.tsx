/**
 * Los dos hooks que le añaden estado React al modelo de la tabla.
 *
 * Se testean con `renderHook` y no montando la página: lo que hay que fijar es
 * el estado (orden, página, selección) y las derivaciones sobre la página
 * descargada, y ninguna de las dos cosas necesita el árbol de la pantalla.
 */
import { describe, it, expect } from "vitest";
import { renderHook, act } from "@testing-library/react";
import type { RowSelectionState } from "@tanstack/react-table";
import { PAGE_SIZE, type ScoringResponse } from "../_hooks/detalle-table-model";
import { useDetalleRows, useDetalleTableState } from "../_hooks/use-detalle-table";
import { PAGINATION, row } from "./detalle-fixtures";


/* ── hooks ──────────────────────────────────────────────────────────── */

describe("useDetalleTableState", () => {
  it("arranca sin orden, en la primera página y sin selección", () => {
    const { result } = renderHook(() =>
      useDetalleTableState({ filterParams: {}, q: "" }),
    );
    expect(result.current.sorting).toEqual([]);
    expect(result.current.pagination).toEqual({ pageIndex: 0, pageSize: PAGE_SIZE });
    expect(result.current.rowSelection).toEqual({});
    expect(result.current.clientSorted).toBe(false);
  });

  it("toggleSort recorre el ciclo y actualiza queryParams", () => {
    const { result } = renderHook(() =>
      useDetalleTableState({ filterParams: { q: "sap" }, q: "sap" }),
    );

    act(() => result.current.toggleSort("importe"));
    expect(result.current.queryParams.sort).toBe("importe");
    expect(result.current.clientSorted).toBe(false);

    act(() => result.current.toggleSort("importe"));
    expect(result.current.queryParams.sort).toBe("-importe");

    act(() => result.current.toggleSort("importe"));
    expect(result.current.queryParams.sort).toBeUndefined();
  });

  it("una columna de cliente marca clientSorted y no viaja al backend", () => {
    const { result } = renderHook(() =>
      useDetalleTableState({ filterParams: {}, q: "" }),
    );
    act(() => result.current.toggleSort("estado"));
    expect(result.current.clientSorted).toBe(true);
    expect(result.current.queryParams.sort).toBeUndefined();
  });

  it("cambiar la búsqueda global vuelve a la primera página", () => {
    const { result, rerender } = renderHook(
      ({ q }: { q: string }) => useDetalleTableState({ filterParams: { q }, q }),
      { initialProps: { q: "" } },
    );

    act(() => result.current.registrarSiguiente(0, "c1"));
    act(() => result.current.irAPagina(1));
    expect(result.current.queryParams.cursor).toBe("c1");

    rerender({ q: "sap" });
    expect(result.current.pagination.pageIndex).toBe(0);
    expect(result.current.queryParams.cursor).toBeUndefined();
    // Los cursores aprendidos eran de otra búsqueda: se olvidan.
    expect(result.current.alcanzables).toBe(1);
  });

  it("sólo se va a páginas cuyo cursor ya se conoce", () => {
    const { result } = renderHook(() => useDetalleTableState({ filterParams: {}, q: "" }));
    expect(result.current.alcanzables).toBe(1);

    // Sin cursor de la 2 no se puede saltar a ella.
    act(() => result.current.irAPagina(2));
    expect(result.current.pagination.pageIndex).toBe(0);

    act(() => result.current.registrarSiguiente(0, "c1"));
    act(() => result.current.registrarSiguiente(0, "otro"));  // ya conocido: no pisa
    act(() => result.current.registrarSiguiente(5, "c6"));  // fuera de secuencia: no entra
    expect(result.current.alcanzables).toBe(2);

    act(() => result.current.irAPagina(1));
    expect(result.current.pagination.pageIndex).toBe(1);
    expect(result.current.queryParams.cursor).toBe("c1");

    act(() => result.current.irAPagina(0));
    expect(result.current.queryParams.cursor).toBeUndefined();
  });

  it("cambiar el orden vuelve a la primera página: el cursor es de otro orden", () => {
    const { result } = renderHook(() => useDetalleTableState({ filterParams: {}, q: "" }));
    act(() => result.current.registrarSiguiente(0, "c1"));
    act(() => result.current.irAPagina(1));
    expect(result.current.pagination.pageIndex).toBe(1);

    act(() => result.current.toggleSort("importe"));
    expect(result.current.pagination.pageIndex).toBe(0);
    expect(result.current.queryParams.cursor).toBeUndefined();
    expect(result.current.queryParams.sort).toBe("importe");
    expect(result.current.alcanzables).toBe(1);
  });

  it("no reinicia la página si la búsqueda no cambia", () => {
    const { result, rerender } = renderHook(
      ({ q }: { q: string }) => useDetalleTableState({ filterParams: {}, q }),
      { initialProps: { q: "sap" } },
    );
    act(() => result.current.setPagination({ pageIndex: 2, pageSize: PAGE_SIZE }));
    rerender({ q: "sap" });
    expect(result.current.pagination.pageIndex).toBe(2);
  });

  it("toggleRow alterna la selección", () => {
    const { result } = renderHook(() =>
      useDetalleTableState({ filterParams: {}, q: "" }),
    );
    act(() => result.current.toggleRow("A"));
    expect(result.current.rowSelection).toEqual({ A: true });
    act(() => result.current.toggleRow("A"));
    expect(result.current.rowSelection).toEqual({});
  });
});

describe("useDetalleRows", () => {
  const items = [
    row({ id_externo: "A", ccaa: "Madrid" }),
    row({ id_externo: "B", ccaa: "Galicia" }),
  ];
  const scoring: ScoringResponse = {
    opportunities: [{ id_externo: "A", score: 70, band: "media", desglose: {} }],
    total_scored: 1,
  };

  function setup(rowSelection: RowSelectionState = {}) {
    const state = { current: rowSelection };
    const hook = renderHook(() =>
      useDetalleRows({
        items,
        total: 60,
        scoring,
        lastViewed: 0,
        activeSort: undefined,
        pagination: PAGINATION,
        rowSelection: state.current,
        setRowSelection: (updater) => {
          state.current =
            typeof updater === "function" ? updater(state.current) : updater;
        },
      }),
    );
    return { hook, state };
  }

  it("calcula totalPages y la ventana desde el total del servidor", () => {
    const { hook } = setup();
    expect(hook.result.current.totalPages).toBe(3);
    expect(hook.result.current.pageWindow).toEqual([0, 1, 2]);
  });

  it("mezcla el scoring en las filas", () => {
    const { hook } = setup();
    expect(hook.result.current.mergedRows[0].score).toBe(70);
    expect(hook.result.current.mergedRows[1].score).toBeUndefined();
  });

  it("selectedItems son filas reales, no ids sueltos", () => {
    const { hook } = setup({ A: true, fantasma: true });
    expect(hook.result.current.selectedIds).toEqual(["A", "fantasma"]);
    expect(hook.result.current.selectedItems.map((r) => r.id_externo)).toEqual(["A"]);
  });

  it("allPageSelected es falso con la página vacía", () => {
    const { result } = renderHook(() =>
      useDetalleRows({
        items: [],
        total: 0,
        scoring: undefined,
        lastViewed: 0,
        pagination: PAGINATION,
        rowSelection: {},
        setRowSelection: () => {},
      }),
    );
    expect(result.current.allPageSelected).toBe(false);
    expect(result.current.totalPages).toBe(1);
  });

  it("allPageSelected solo con todas las filas visibles marcadas", () => {
    expect(setup({ A: true }).hook.result.current.allPageSelected).toBe(false);
    expect(setup({ A: true, B: true }).hook.result.current.allPageSelected).toBe(true);
  });

  it("toggleAllPage marca la página entera y luego la limpia", () => {
    const { hook, state } = setup();
    act(() => hook.result.current.toggleAllPage());
    expect(state.current).toEqual({ A: true, B: true });

    const marcada = setup({ A: true, B: true });
    act(() => marcada.hook.result.current.toggleAllPage());
    expect(marcada.state.current).toEqual({});
  });

  it("tolera `items` y `total` sin definir mientras carga", () => {
    const { result } = renderHook(() =>
      useDetalleRows({
        items: undefined,
        total: undefined,
        scoring: null,
        lastViewed: 0,
        pagination: PAGINATION,
        rowSelection: {},
        setRowSelection: () => {},
      }),
    );
    expect(result.current.mergedRows).toEqual([]);
    expect(result.current.totalPages).toBe(1);
  });

  it("limpia score, band y desglose de filas cacheadas de otra página al cambiar de organización", () => {
    const pagina1 = [row({ id_externo: "A", ccaa: "Madrid" })];
    const pagina2 = [row({ id_externo: "C", ccaa: "Cataluña" })];
    const scoringOrgA: ScoringResponse = {
      opportunities: [{ id_externo: "A", score: 85, band: "alta", desglose: { ccaa: 30 } }],
      total_scored: 1,
    };
    const scoringOrgB: ScoringResponse = {
      opportunities: [{ id_externo: "C", score: 42, band: "baja", desglose: { ccaa: 5 } }],
      total_scored: 1,
    };

    const { result, rerender } = renderHook(
      ({
        filas,
        puntaje,
        seleccion,
        organizationId,
      }: {
        filas: typeof pagina1;
        puntaje: ScoringResponse | undefined;
        seleccion: RowSelectionState;
        organizationId: number | null;
      }) =>
        useDetalleRows({
          items: filas,
          total: 50,
          scoring: puntaje,
          lastViewed: 0,
          pagination: PAGINATION,
          rowSelection: seleccion,
          setRowSelection: () => {},
          organizationId,
        }),
      {
        initialProps: {
          filas: pagina1,
          puntaje: scoringOrgA as ScoringResponse | undefined,
          seleccion: { A: true } as RowSelectionState,
          organizationId: 7 as number | null,
        },
      },
    );

    expect(result.current.selectedItems[0]).toMatchObject({
      id_externo: "A",
      score: 85,
      band: "alta",
      desglose: { ccaa: 30 },
    });

    // Paginamos a la página 2 y cambiamos a la Organización B: «A» sigue
    // seleccionada para comparar, pero sin el score de la Organización A.
    rerender({
      filas: pagina2,
      puntaje: scoringOrgB,
      seleccion: { A: true, C: true },
      organizationId: 9,
    });

    const porId = Object.fromEntries(result.current.selectedItems.map((r) => [r.id_externo, r]));
    expect(porId.A.score).toBeUndefined();
    expect(porId.A.band).toBeUndefined();
    expect(porId.A.desglose).toBeUndefined();
    expect(porId.C).toMatchObject({ score: 42, band: "baja", desglose: { ccaa: 5 } });
  });
});
