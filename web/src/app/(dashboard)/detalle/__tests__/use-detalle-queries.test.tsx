/**
 * El total del listado de Detalle, un `COUNT(*)` sobre el histórico, sólo lo
 * cuenta la primera página; las siguientes enseñan el de su conjunto. Se montan
 * juntos el estado de la tabla y las consultas porque la regla vive entre los dos.
 */
import * as React from "react";
import { beforeEach, expect, it } from "vitest";
import { act, renderHook, waitFor } from "@testing-library/react";
import { crearQueryClient } from "@/components/providers";
import { ApiError } from "@/lib/api-client";
import { TIPO_CONSULTA_CANCELADA } from "@/lib/query-feedback";
import { conProveedores } from "@/test/proveedores";
import { apiResponde, pedidas, servir } from "@/test/respuesta-api";
import type { LicitacionDetail } from "@/lib/licitacion-detail";
import { useDetalleQueries } from "../_hooks/use-detalle-queries";
import { useDetalleTableState } from "../_hooks/use-detalle-table";
import { tituloDePestana } from "../_hooks/use-ficha-abierta";
import { row } from "./detalle-fixtures";

/** Los parámetros de cada listado pedido, en orden. */
let listados: URLSearchParams[];

beforeEach(() => {
  listados = [];
  servir((url) => {
    const { pathname, searchParams } = new URL(url, "http://localhost");
    if (!pathname.endsWith("/licitaciones/cursor")) return { opportunities: [] };
    listados.push(searchParams);
    const cursor = searchParams.get("cursor");
    const prefijo = searchParams.get("ccaa") ?? "todas";
    return {
      items: [row({ id_externo: `${prefijo}-${cursor ?? "p1"}` })],
      limit: 25,
      has_more: true,
      next_cursor: cursor ? `${cursor}+` : "c1",
      // Como el backend: el total sólo si se pidió.
      ...(searchParams.get("with_total") === "true" ? { total: prefijo === "todas" ? 812 : 40 } : {}),
    };
  });
});

/** Estado de la tabla y consultas, cableados como en la página. */
function useListado(filterParams: Record<string, string>) {
  const tabla = useDetalleTableState({ filterParams, q: "" });
  const queries = useDetalleQueries({ queryParams: tabla.queryParams });
  const { registrarSiguiente } = tabla;
  const siguiente = queries.isPlaceholderData ? undefined : queries.data?.next_cursor;
  React.useEffect(
    () => registrarSiguiente(tabla.pagination.pageIndex, siguiente),
    [registrarSiguiente, tabla.pagination.pageIndex, siguiente],
  );
  return { tabla, queries };
}

/** El listado con su primera página cargada. */
async function montar() {
  const { result, rerender } = renderHook((filtros: Record<string, string>) => useListado(filtros), {
    wrapper: conProveedores(),
    initialProps: {},
  });
  await waitFor(() => expect(result.current.queries.data?.total).toBe(812));
  await waitFor(() => expect(result.current.tabla.alcanzables).toBe(2));
  const llega = (id: string) => waitFor(() => expect(result.current.queries.data?.items[0].id_externo).toBe(id));
  return { result, rerender, llega };
}

/** El último listado pedido es una primera página y vuelve a contar. */
function vuelveAContar() {
  expect(listados.at(-1)!.get("with_total")).toBe("true");
  expect(listados.at(-1)!.has("cursor")).toBe(false);
}

it("la primera página pide el total; las siguientes no, pero conservan el «de N»", async () => {
  const { result, llega } = await montar();
  act(() => result.current.tabla.irAPagina(1));
  await llega("todas-c1");

  const [primera, segunda] = listados;
  expect(primera.get("with_total")).toBe("true");
  expect(segunda.get("cursor")).toBe("c1");
  expect(segunda.has("with_total")).toBe(false);
  expect(result.current.queries.data?.total).toBe(812);
});

it("cambiar los filtros vuelve a pedir el total, y el anterior no se arrastra", async () => {
  const { result, rerender, llega } = await montar();
  rerender({ ccaa: "MD" });
  await llega("MD-p1");

  expect(result.current.queries.data?.total).toBe(40);
  expect(listados.at(-1)!.get("ccaa")).toBe("MD");
  vuelveAContar();
});

it("un listado cortado por tiempo lo dice a la primera, sin repetir la consulta", async () => {
  const api = apiResponde(503, { type: TIPO_CONSULTA_CANCELADA, detail: "Acota los filtros." });
  const { result } = renderHook(() => useDetalleQueries({ queryParams: { q: "ia" } }), {
    wrapper: conProveedores(crearQueryClient()),
  });

  await waitFor(() => expect(result.current.error).toBeInstanceOf(ApiError));
  expect(pedidas(api, "/licitaciones/cursor")).toHaveLength(1);
});

it.each([
  [
    { titulo: "El objeto del contrato es el servicio de limpieza", expediente: "2026/0410" },
    "servicio de limpieza · 2026/0410",
  ],
  [{ titulo: "Mantenimiento ".repeat(9), expediente: null }, `${"Mantenimiento ".repeat(9).slice(0, 60)}… · EXP-1`],
  [{ titulo: null, expediente: "2026/0410" }, "2026/0410"],
])("tituloDePestana(%j)", (campos, esperado) => {
  expect(tituloDePestana({ id_externo: "EXP-1", ...campos } as LicitacionDetail)).toBe(esperado);
});

it("cambiar el orden también vuelve a la primera página y a contar", async () => {
  const { result, llega } = await montar();
  act(() => result.current.tabla.irAPagina(1));
  await llega("todas-c1");

  act(() => result.current.tabla.toggleSort("importe"));
  await waitFor(() => expect(listados.at(-1)!.get("sort")).toBe("importe"));
  vuelveAContar();
});
