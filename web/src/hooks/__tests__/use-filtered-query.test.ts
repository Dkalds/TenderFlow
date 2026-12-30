/** Cómo se componen la ruta y la clave lo prueba `lib/__tests__/filtered-query.test.ts`. */
import { waitFor } from "@testing-library/react";
import { QueryCache, QueryClient } from "@tanstack/react-query";
import { afterEach, describe, expect, expectTypeOf, it, vi } from "vitest";
import { useFilteredQuery } from "@/hooks/use-filtered-query";
import { urlApi } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { debeReintentar } from "@/lib/query-feedback";
import { limpiar, montar, pedidas, servir } from "./entorno";
import { jsonResponse } from "./fetch-call";

const RUTA = "/api/v1/analytics/overview";

let filtros: Record<string, string> = {};
vi.mock("@/lib/filters", () => ({ useFilterParams: () => filtros }));

afterEach(() => {
  limpiar();
  filtros = {};
});

describe("useFilteredQuery", () => {
  it("sin filtros pide la ruta tal cual, con la cookie de sesión y la señal para cancelar", async () => {
    const fetchMock = servir(() => ({}));

    const { result } = montar(() => useFilteredQuery(["noop"], RUTA));
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(fetchMock).toHaveBeenCalledWith(RUTA, {
      credentials: "include",
      signal: expect.any(AbortSignal),
      headers: { "Content-Type": "application/json" },
    });
    expectTypeOf(result.current.data).toEqualTypeOf<Schemas["OverviewResult"] | undefined>();
  });

  it("los filtros ganan a los parámetros extra, y estos a la query fija de la ruta", async () => {
    filtros = { estado: "adjudicada", tecnologia: "SAP" };
    const fetchMock = servir(() => ({}));

    montar(() =>
      useFilteredQuery(["trends"], urlApi("/api/v1/analytics/trends", {}, { group_by: "month" }), undefined, {
        group_by: "day",
        estado: "publicada",
        page: "2",
      }),
    );

    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    expect(pedidas(fetchMock)).toEqual([
      "GET /api/v1/analytics/trends?group_by=day&estado=adjudicada&page=2&tecnologia=SAP",
    ]);
  });

  it("devuelve el dato de una ruta con parámetros, con el tipo de su esquema", async () => {
    const payload = { id: 1, title: "Licitación test" };
    const fetchMock = servir(() => payload);

    const { result } = montar(() =>
      useFilteredQuery(["licitacion"], urlApi("/api/v1/licitaciones/{id_externo}", { id_externo: "1" })),
    );

    await waitFor(() => expect(result.current.data).toEqual(payload));
    expect(pedidas(fetchMock)).toEqual(["GET /api/v1/licitaciones/1"]);
    expectTypeOf(result.current.data).toEqualTypeOf<Schemas["LicitacionDetail"] | undefined>();
  });

  it("un 401 lleva a /login con la vuelta a la pantalla", async () => {
    servir(() => jsonResponse(null, 401));
    vi.stubGlobal("location", { href: "", pathname: "/protected", search: "" });

    const { result } = montar(() => useFilteredQuery(["auth"], RUTA));
    await waitFor(() => expect(result.current.isError).toBe(true));

    expect(window.location.href).toBe("/login?redirect=%2Fprotected");
  });

  it("un error HTTP llega como Error con el detalle de la API", async () => {
    servir(() => jsonResponse({ detail: "Service unavailable" }, 503));

    const { result } = montar(() => useFilteredQuery(["err503"], RUTA));
    await waitFor(() => expect(result.current.isError).toBe(true));

    expect(result.current.error).toBeInstanceOf(Error);
    expect(result.current.error?.message).toBe("Service unavailable");
  });

  it("cambiar un filtro pide la ruta nueva y aborta la anterior sin aviso, reintento ni estado de error", async () => {
    // Sin `signal`, la petición obsoleta seguía hasta el final en la API: en Resumen, ~7 agregados por tecla.
    const fetchMock = servir((url, _metodo, init) =>
      url.includes("q=second")
        ? { q: "second" }
        : new Promise((_, reject) => {
            init?.signal?.addEventListener("abort", () => reject(new DOMException("abortada", "AbortError")));
          }),
    );
    const onError = vi.fn();
    const client = new QueryClient({
      queryCache: new QueryCache({ onError }),
      defaultOptions: { queries: { retry: debeReintentar, retryDelay: 0 } },
    });

    filtros = { q: "first" };
    const { result, rerender } = montar(() => useFilteredQuery(["busqueda"], RUTA), { client });
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    const señal = fetchMock.mock.calls[0][1]?.signal;
    expect(señal?.aborted).toBe(false);

    filtros = { q: "second" };
    rerender();

    await waitFor(() => expect(result.current.data).toEqual({ q: "second" }));
    expect(señal?.aborted).toBe(true);
    expect(onError).not.toHaveBeenCalled();
    expect(pedidas(fetchMock)).toEqual([`GET ${RUTA}?q=first`, `GET ${RUTA}?q=second`]);
    expect(
      client
        .getQueryCache()
        .getAll()
        .map((query) => query.state.status),
    ).not.toContain("error");
  });
});

describe("urlApi", () => {
  it("sustituye los parámetros de ruta codificados y añade la query fija", () => {
    expect(urlApi("/api/v1/analytics/organos/{organo}", { organo: "Ayto. de A/B" })).toBe(
      "/api/v1/analytics/organos/Ayto.%20de%20A%2FB",
    );
    expect(urlApi("/api/v1/analytics/trends", {}, { group_by: "day" })).toBe("/api/v1/analytics/trends?group_by=day");
    expect(urlApi("/api/v1/analytics/overview")).toBe("/api/v1/analytics/overview");
  });
});
