import { afterEach, describe, expect, it, vi } from "vitest";
import { act, renderHook, waitFor } from "@testing-library/react";

vi.mock("@/lib/toast", () => ({ toast: { error: vi.fn(), success: vi.fn() } }));
vi.mock("@/lib/analytics", () => ({ registrarEvento: vi.fn() }));

import { toast } from "@/lib/toast";
import { registrarEvento } from "@/lib/analytics";
import {
  useWatchlistItems,
  useAddWatchlistItem,
  useRemoveWatchlistItem,
  useSetWatchlistNota,
  type WatchlistItem,
} from "@/hooks/use-watchlist-items";
import { callCredentials, callMethod, callUrl, jsonResponse } from "./fetch-call";
import { conProveedores } from "@/test/proveedores";
import { crearQueryClientDePrueba } from "@/test/query-client";
import { cuerpoEnviado } from "@/test/respuesta-api";

const item = (id: number): WatchlistItem => ({
  id,
  id_externo: `EXT-${id}`,
  created_at: `2024-01-0${id}T00:00:00Z`,
  organization_id: null,
  visibility: null,
  titulo: `Licitación ${id}`,
  importe: id * 1000,
  estado: "PUB",
  fecha_publicacion: `2024-01-0${id}`,
  fecha_limite: null,
});
const ITEMS = [item(1), item(2)];

/** Monta el hook con `items` ya en la caché. */
function montar<T>(hook: () => T, items: WatchlistItem[] = ITEMS) {
  const qc = crearQueryClientDePrueba();
  qc.setQueryData(["watchlist-items"], items);
  const { result } = renderHook(hook, { wrapper: conProveedores(qc) });
  return { result, enCache: () => qc.getQueryData<WatchlistItem[]>(["watchlist-items"]) };
}

function doblarFetch() {
  const fetchMock = vi.fn<typeof fetch>();
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

/** `fetch` que no responde hasta que se llama a la función devuelta: deja ver el estado optimista. */
function fetchPendiente() {
  const { promise, resolve } = Promise.withResolvers<Response>();
  const fetchMock = doblarFetch().mockImplementation(async () => (await promise).clone());
  return { fetchMock, responder: resolve };
}

afterEach(() => {
  vi.clearAllMocks();
  vi.unstubAllGlobals();
});

it("useWatchlistItems pide la lista con la cookie de sesión", async () => {
  const fetchMock = doblarFetch().mockResolvedValue(jsonResponse({ items: ITEMS }));
  const { result } = renderHook(() => useWatchlistItems(), { wrapper: conProveedores() });

  await waitFor(() => expect(result.current.isSuccess).toBe(true));

  expect(result.current.data).toEqual(ITEMS);
  const call = fetchMock.mock.calls[0];
  expect(callUrl(call)).toBe("/api/v1/watchlist/items?limit=2000");
  expect(callMethod(call)).toBe("GET");
  // Sin `include` la petición sale anónima y la lista vuelve vacía en vez de fallar.
  expect(callCredentials(call)).toBe("include");
});

describe("alta y baja optimistas", () => {
  it("añade a la caché antes de que responda el POST y luego guarda lo creado", async () => {
    const { responder } = fetchPendiente();
    const { result, enCache } = montar(useAddWatchlistItem);

    act(() => result.current.mutate("EXT-NEW"));
    await waitFor(() => expect(enCache()?.some((i) => i.id_externo === "EXT-NEW")).toBe(true));
    expect(enCache()).toHaveLength(3);

    const creado = { ...item(9), id_externo: "EXT-NEW" };
    responder(jsonResponse(creado, 201));

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(enCache()).toContainEqual(creado);
    // Sin el `id_externo`, que identifica el negocio del cliente.
    expect(registrarEvento).toHaveBeenCalledWith("licitacion_seguida", { accion: "seguir" });
  });

  it("quita de la caché antes de que responda el DELETE", async () => {
    const { responder } = fetchPendiente();
    const { result, enCache } = montar(useRemoveWatchlistItem);

    act(() => result.current.mutate("EXT-1"));
    await waitFor(() => expect(enCache()).toEqual([ITEMS[1]]));

    responder(new Response(null, { status: 204 }));
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(enCache()).toEqual([ITEMS[1]]);
  });

  it.each([
    { accion: "alta", hook: useAddWatchlistItem, id: "EXT-FAIL", aviso: "No se pudo añadir a favoritos" },
    { accion: "baja", hook: useRemoveWatchlistItem, id: "EXT-1", aviso: "No se pudo quitar de favoritos" },
  ])("si la $accion falla, la lista vuelve como estaba, se avisa y no cuenta en la métrica", async (caso) => {
    doblarFetch().mockResolvedValue(jsonResponse({ detail: "boom" }, 500));
    const { result, enCache } = montar<ReturnType<typeof useAddWatchlistItem | typeof useRemoveWatchlistItem>>(
      caso.hook,
    );

    act(() => result.current.mutate(caso.id));

    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(enCache()).toEqual(ITEMS);
    expect(toast.error).toHaveBeenCalledWith(caso.aviso, expect.anything());
    expect(registrarEvento).not.toHaveBeenCalled();
  });
});

describe("useSetWatchlistNota (CU-03)", () => {
  it("pinta la nota antes de que responda el PUT y la manda a la ruta del favorito", async () => {
    const { fetchMock, responder } = fetchPendiente();
    const { result, enCache } = montar(useSetWatchlistNota);

    act(() => result.current.mutate({ idExterno: "PA-S 2026/000058", nota: "x" }));
    act(() => result.current.mutate({ idExterno: "EXT-1", nota: "  Llamar al cliente  " }));
    await waitFor(() => expect(enCache()?.[0].nota).toBe("Llamar al cliente"));

    // Los `id_externo` de PLACSP llevan barras y espacios: van escapados.
    expect(callUrl(fetchMock.mock.calls[0])).toBe("/api/v1/watchlist/items/PA-S%202026%2F000058/nota");
    expect(callUrl(fetchMock.mock.calls[1])).toBe("/api/v1/watchlist/items/EXT-1/nota");
    expect(callMethod(fetchMock.mock.calls[1])).toBe("PUT");
    expect(cuerpoEnviado(fetchMock, 1)).toEqual({ nota: "Llamar al cliente" });

    responder(jsonResponse({ nota: "Llamar al cliente" }));
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
  });

  it("una nota vacía se manda como null, que es como la API la borra", async () => {
    const fetchMock = doblarFetch().mockResolvedValue(jsonResponse({ nota: null }));
    const { result } = montar(useSetWatchlistNota);

    act(() => result.current.mutate({ idExterno: "EXT-1", nota: "   " }));

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(cuerpoEnviado(fetchMock)).toEqual({ nota: null });
  });

  it("si la API la rechaza vuelve la nota anterior, y un 404 dice por qué", async () => {
    doblarFetch().mockResolvedValue(jsonResponse({ detail: "Favorito no encontrado." }, 404));
    const { result, enCache } = montar(useSetWatchlistNota, [{ ...ITEMS[0], nota: "anterior" }]);

    act(() => result.current.mutate({ idExterno: "EXT-1", nota: "nueva" }));

    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(enCache()?.[0].nota).toBe("anterior");
    expect(toast.error).toHaveBeenCalledWith("No se pudo guardar la nota", {
      description: "Solo puedes anotar los favoritos que sigues tú",
    });
  });
});
