/** Los dos hooks que añaden estado React al modelo de la tabla: orden, página y selección, y lo que se deriva. */
import { describe, it, expect } from "vitest";
import { renderHook, act } from "@testing-library/react";
import type { RowSelectionState } from "@tanstack/react-table";
import { PAGE_SIZE } from "../_hooks/detalle-table-model";
import { useDetalleRows, useDetalleTableState } from "../_hooks/use-detalle-table";
import { PAGINATION, row } from "./detalle-fixtures";

describe("useDetalleTableState", () => {
  function montar(inicial = "") {
    const { result, rerender } = renderHook(({ q }) => useDetalleTableState({ filterParams: { q }, q }), {
      initialProps: { q: inicial },
    });
    return { tabla: () => result.current, buscar: (q: string) => rerender({ q }) };
  }

  /** En la segunda página, a la que se llega con el cursor `c1`. */
  function enLaSegunda() {
    const vista = montar();
    act(() => vista.tabla().registrarSiguiente(0, "c1"));
    act(() => vista.tabla().irAPagina(1));
    expect(vista.tabla().pagination.pageIndex).toBe(1);
    expect(vista.tabla().queryParams.cursor).toBe("c1");
    return vista;
  }

  it("arranca sin orden, en la primera página y sin selección", () => {
    const { sorting, pagination, rowSelection, clientSorted, alcanzables } = montar().tabla();
    expect({ sorting, pagination, rowSelection, clientSorted, alcanzables }).toEqual({
      sorting: [],
      pagination: { pageIndex: 0, pageSize: PAGE_SIZE },
      rowSelection: {},
      clientSorted: false,
      alcanzables: 1,
    });
  });

  it("toggleSort recorre asc → desc → sin orden y actualiza queryParams", () => {
    const { tabla } = montar("sap");
    const pasos = [1, 2, 3].map(() => {
      act(() => tabla().toggleSort("importe"));
      return [tabla().sorting, tabla().queryParams.sort, tabla().clientSorted];
    });
    expect(pasos).toEqual([
      [[{ id: "importe", desc: false }], "importe", false],
      [[{ id: "importe", desc: true }], "-importe", false],
      [[], undefined, false],
    ]);
  });

  it("una columna de cliente marca clientSorted y no viaja al backend", () => {
    const { tabla } = montar();
    act(() => tabla().toggleSort("estado"));
    expect(tabla().clientSorted).toBe(true);
    expect(tabla().queryParams.sort).toBeUndefined();
  });

  it("con un recorte por cierre entra por lo que antes vence, y al quitarlo vuelve a lo más reciente", () => {
    const { result, rerender } = renderHook(
      (filterParams: Record<string, string>) => useDetalleTableState({ filterParams, q: "" }),
      { initialProps: { cierre_hasta: "2026-08-27" } as Record<string, string> },
    );
    expect(result.current.sorting).toEqual([{ id: "fecha_limite", desc: false }]);
    // Se ordena sobre la página cargada, y el pie lo dice.
    expect(result.current.clientSorted).toBe(true);

    rerender({});
    expect(result.current.sorting).toEqual([]);
  });

  it("el orden elegido manda sobre el del recorte, también «sin orden»", () => {
    const { result } = renderHook(() => useDetalleTableState({ filterParams: { cierre_hasta: "2026-08-27" }, q: "" }));
    act(() => result.current.toggleSort("fecha_limite"));
    expect(result.current.sorting).toEqual([{ id: "fecha_limite", desc: true }]);
    act(() => result.current.setSorting([]));
    expect(result.current.sorting).toEqual([]);
  });

  it("cambiar la búsqueda vuelve a la primera página y olvida los cursores; repetirla, no", () => {
    const { tabla, buscar } = enLaSegunda();
    buscar("");
    expect(tabla().pagination.pageIndex).toBe(1);

    buscar("sap");
    expect(tabla().pagination.pageIndex).toBe(0);
    expect(tabla().queryParams.cursor).toBeUndefined();
    expect(tabla().alcanzables).toBe(1);
  });

  it("cambiar el orden vuelve a la primera página: el cursor es de otro orden", () => {
    const { tabla } = enLaSegunda();
    act(() => tabla().toggleSort("importe"));
    expect(tabla().pagination.pageIndex).toBe(0);
    expect(tabla().queryParams.cursor).toBeUndefined();
    expect(tabla().queryParams.sort).toBe("importe");
    expect(tabla().alcanzables).toBe(1);
  });

  it("sólo se va a páginas cuyo cursor ya se conoce", () => {
    const { tabla } = montar();
    act(() => tabla().irAPagina(2));
    expect(tabla().pagination.pageIndex).toBe(0);

    act(() => tabla().registrarSiguiente(0, "c1"));
    act(() => tabla().registrarSiguiente(0, "otro")); // ya conocido: no pisa
    act(() => tabla().registrarSiguiente(5, "c6")); // fuera de secuencia: no entra
    expect(tabla().alcanzables).toBe(2);

    act(() => tabla().irAPagina(1));
    expect(tabla().pagination.pageIndex).toBe(1);
    expect(tabla().queryParams.cursor).toBe("c1");

    act(() => tabla().irAPagina(0));
    expect(tabla().queryParams.cursor).toBeUndefined();
  });

  it("toggleRow alterna la selección", () => {
    const { tabla } = montar();
    act(() => tabla().toggleRow("A"));
    expect(tabla().rowSelection).toEqual({ A: true });
    act(() => tabla().toggleRow("A"));
    expect(tabla().rowSelection).toEqual({});
  });
});

describe("useDetalleRows", () => {
  type Entrada = Parameters<typeof useDetalleRows>[0];
  const puntuada = (id_externo: string, score: number, band: string, ccaa: number) => ({
    opportunities: [{ id_externo, score, band, desglose: { ccaa } }],
    total_scored: 1,
  });

  /** Dos filas, «A» y «B», de un total de 60; solo «A» tiene puntuación. */
  function montar(cambios: Partial<Entrada> = {}) {
    const seleccion: { actual: RowSelectionState } = { actual: cambios.rowSelection ?? {} };
    const base: Entrada = {
      items: [row({ id_externo: "A" }), row({ id_externo: "B" })],
      total: 60,
      scoring: puntuada("A", 85, "alta", 30),
      lastViewed: 0,
      pagination: PAGINATION,
      rowSelection: seleccion.actual,
      setRowSelection: (updater) => {
        seleccion.actual = typeof updater === "function" ? updater(seleccion.actual) : updater;
      },
      ...cambios,
    };
    const { result, rerender } = renderHook((props: Entrada) => useDetalleRows(props), { initialProps: base });
    const cambiar = (otros: Partial<Entrada>) => rerender({ ...base, ...otros });
    return { filas: () => result.current, seleccion, cambiar };
  }

  it("pagina con el total del servidor y mezcla el scoring en las filas", () => {
    const filas = montar().filas();
    expect(filas.totalPages).toBe(3);
    expect(filas.pageWindow).toEqual([0, 1, 2]);
    expect(filas.mergedRows.map((r) => r.score)).toEqual([85, undefined]);
  });

  it("selectedItems son filas reales, no ids sueltos", () => {
    const { filas } = montar({ rowSelection: { A: true, fantasma: true } });
    expect(filas().selectedItems.map((r) => r.id_externo)).toEqual(["A"]);
  });

  it.each([
    ["vacía", { items: [], total: 0, scoring: undefined }],
    ["cargando", { items: undefined, total: undefined, scoring: null }],
  ])("con la página %s hay una página, sin filas ni «todas seleccionadas»", (_, cambios) => {
    expect(montar(cambios).filas()).toMatchObject({ mergedRows: [], totalPages: 1, allPageSelected: false });
  });

  it("toggleAllPage marca la página, salvo que ya lo esté entera: entonces la limpia", () => {
    const parcial = montar({ rowSelection: { A: true } });
    expect(parcial.filas().allPageSelected).toBe(false);
    act(() => parcial.filas().toggleAllPage());
    expect(parcial.seleccion.actual).toEqual({ A: true, B: true });

    const entera = montar({ rowSelection: { A: true, B: true } });
    expect(entera.filas().allPageSelected).toBe(true);
    act(() => entera.filas().toggleAllPage());
    expect(entera.seleccion.actual).toEqual({});
  });

  it("al cambiar de organización, lo seleccionado en otra página pierde la puntuación de la anterior", () => {
    const { filas, cambiar } = montar({ rowSelection: { A: true }, organizationId: 7 });
    expect(filas().selectedItems).toMatchObject([{ id_externo: "A", score: 85, band: "alta", desglose: { ccaa: 30 } }]);

    // Otra página y otra organización: «A» sigue seleccionada para comparar.
    cambiar({
      items: [row({ id_externo: "C" })],
      scoring: puntuada("C", 42, "baja", 5),
      rowSelection: { A: true, C: true },
      organizationId: 9,
    });
    const porId = Object.fromEntries(filas().selectedItems.map((r) => [r.id_externo, r]));
    expect([porId.A.score, porId.A.band, porId.A.desglose]).toEqual([undefined, undefined, undefined]);
    expect(porId.C).toMatchObject({ score: 42, band: "baja", desglose: { ccaa: 5 } });
  });
});
