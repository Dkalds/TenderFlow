import { describe, expect, it, vi } from "vitest";
import { act, renderHook, waitFor } from "@testing-library/react";

vi.mock("@/lib/toast", () => ({ toast: { error: vi.fn(), success: vi.fn(), dismiss: vi.fn() } }));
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
import { conProveedores } from "@/test/proveedores";
import { crearQueryClientDePrueba } from "@/test/query-client";
import {
  apiResponde,
  callCredentials,
  cuerpoEnviado,
  escrituras,
  pedidas,
  respuesta,
  servir,
} from "@/test/respuesta-api";

const item = (id: number): WatchlistItem => ({
  id,
  id_externo: `EXT-${id}`,
  created_at: `2024-01-0${id}T00:00:00Z`,
  organization_id: null,
  visibility: null,
  titulo: `Licitación ${id}`,
  organo_contratacion: null,
  importe: id * 1000,
  estado: "PUB",
  fecha_publicacion: `2024-01-0${id}`,
  fecha_limite: null,
  admite_empresas: false,
});
const ITEMS = [item(1), item(2)];

/** Monta el hook con `items` ya en la caché. */
function montar<T>(hook: () => T, items: WatchlistItem[] = ITEMS) {
  const qc = crearQueryClientDePrueba();
  qc.setQueryData(["watchlist-items"], items);
  const { result } = renderHook(hook, { wrapper: conProveedores(qc) });
  return { result, enCache: () => qc.getQueryData<WatchlistItem[]>(["watchlist-items"]) };
}

/** `fetch` que no responde hasta que se llama a `responder`: deja ver el estado optimista. */
function fetchPendiente() {
  const { promise, resolve } = Promise.withResolvers<Response>();
  return { fetchMock: servir(() => promise), responder: resolve };
}

it("useWatchlistItems pide la lista con la cookie de sesión", async () => {
  const fetchMock = apiResponde(200, { items: ITEMS });
  const { result } = renderHook(() => useWatchlistItems(), { wrapper: conProveedores() });

  await waitFor(() => expect(result.current.isSuccess).toBe(true));

  expect(result.current.data).toEqual(ITEMS);
  expect(pedidas(fetchMock)).toEqual(["GET /api/v1/watchlist/items?limit=2000"]);
  // Sin `include` la petición sale anónima y la lista vuelve vacía en vez de fallar.
  expect(callCredentials(fetchMock.mock.calls[0])).toBe("include");
});

describe("alta y baja optimistas", () => {
  it("añade a la caché antes de que responda el POST y luego guarda lo creado", async () => {
    const { responder } = fetchPendiente();
    const { result, enCache } = montar(useAddWatchlistItem);

    act(() => result.current.mutate("EXT-NEW"));
    await waitFor(() => expect(enCache()?.some((i) => i.id_externo === "EXT-NEW")).toBe(true));
    expect(enCache()).toHaveLength(3);

    const creado = { ...item(9), id_externo: "EXT-NEW" };
    responder(respuesta(201, creado));

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(enCache()).toContainEqual(creado);
    // Sin el `id_externo`, que identifica el negocio del cliente.
    expect(registrarEvento).toHaveBeenCalledWith("licitacion_seguida", { accion: "seguir" });
  });

  it("quita de la caché antes de que responda el DELETE", async () => {
    const { fetchMock, responder } = fetchPendiente();
    const idExterno = "PA-S 2026/000058";
    const { result, enCache } = montar(useRemoveWatchlistItem, [{ ...ITEMS[0], id_externo: idExterno }, ITEMS[1]]);

    act(() => result.current.mutate(idExterno));
    await waitFor(() => expect(enCache()).toEqual([ITEMS[1]]));
    // Sin escapar, la ruta no casa y el favorito no se puede quitar.
    await waitFor(() => expect(pedidas(fetchMock)).toEqual(["DELETE /api/v1/watchlist/items/PA-S%202026%2F000058"]));

    responder(respuesta(204));
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(enCache()).toEqual([ITEMS[1]]);
  });

  it.each([200, 500])(
    "volver a seguir lo que se acaba de quitar repone su nota (la API contesta %i)",
    async (status) => {
      let contesta = status;
      const fetchMock = servir((_url, metodo) => {
        if (metodo === "DELETE") return respuesta(204);
        return metodo === "POST"
          ? respuesta(201, { id: 9, id_externo: "A/1" })
          : respuesta(contesta, { nota: "Lote 2" });
      });
      const { result, enCache } = montar(
        () => ({ alta: useAddWatchlistItem(), baja: useRemoveWatchlistItem() }),
        // Sale dos veces: la que comparte alguien del equipo no trae tu nota.
        [
          { ...item(2), id_externo: "A/1" },
          { ...item(1), id_externo: "A/1", nota: "Lote 2" },
        ],
      );
      await act(() => result.current.baja.mutateAsync("A/1"));
      expect(enCache()).toEqual([]);

      await act(() => result.current.alta.mutateAsync("A/1"));
      expect(enCache()).toEqual([expect.objectContaining({ id: 9, titulo: "Licitación 1", nota: "Lote 2" })]);
      expect(escrituras(fetchMock).slice(1)).toEqual([
        ["POST", "/api/v1/watchlist/items", { id_externo: "A/1" }],
        ["PUT", "/api/v1/watchlist/items/A%2F1/nota", { nota: "Lote 2" }],
      ]);
      if (status === 200) {
        expect(toast.error).not.toHaveBeenCalled();
        return;
      }
      // Se sigue igualmente, y lo escrito queda a la vista hasta que se guarda: no hay otra copia.
      const aviso = { description: "Lote 2", duration: Infinity, closeButton: true };
      expect(toast.error).toHaveBeenCalledExactlyOnceWith(expect.any(String), expect.objectContaining(aviso));
      const { id, action } = vi.mocked(toast.error).mock.lastCall![1] as unknown as {
        id: string;
        action: { onClick: (evento: Pick<Event, "preventDefault">) => void };
      };
      vi.mocked(toast.dismiss).mockClear();
      const evento = { preventDefault: vi.fn() };
      action.onClick(evento);
      // El aviso no se cierra al pulsar: solo cuando la nota está guardada.
      await waitFor(() => expect(toast.error).toHaveBeenCalledTimes(2));
      expect(evento.preventDefault).toHaveBeenCalledOnce();
      expect(toast.dismiss).not.toHaveBeenCalled();

      contesta = 200;
      action.onClick(evento);
      await waitFor(() => expect(toast.dismiss).toHaveBeenCalledExactlyOnceWith(id));
      expect(escrituras(fetchMock).at(-1)).toEqual(["PUT", "/api/v1/watchlist/items/A%2F1/nota", { nota: "Lote 2" }]);
      expect(toast.error).toHaveBeenCalledTimes(2);
    },
  );

  it("varias altas a la vez piden la lista una sola vez, con la última", async () => {
    const fetchMock = servir((_url, metodo) => (metodo === "POST" ? respuesta(201, item(9)) : { items: ITEMS }));
    const { result } = montar(() => ({ lista: useWatchlistItems(), alta: useAddWatchlistItem() }));
    const listas = () => pedidas(fetchMock, "GET ").length;
    await waitFor(() => expect(result.current.lista.isFetching).toBe(false));
    const antes = listas();

    await act(() => Promise.all(["A", "B", "C"].map((id) => result.current.alta.mutateAsync(id))));

    await waitFor(() => expect(listas()).toBeGreaterThan(antes));
    await waitFor(() => expect(result.current.lista.isFetching).toBe(false));
    expect(listas() - antes).toBe(1);
  });

  it.each([
    { accion: "alta", hook: useAddWatchlistItem, antes: [item(4)], quedan: ["EXT-3", "EXT-1", "EXT-4"] },
    {
      accion: "baja",
      hook: useRemoveWatchlistItem,
      antes: [item(1), item(2), item(3), item(4)],
      // El orden lo repone la lista que se vuelve a pedir al acabar.
      quedan: ["EXT-4", "EXT-2"],
    },
  ])("si una $accion falla mientras otras siguen en vuelo, solo vuelve atrás la suya", async (caso) => {
    const { promise } = Promise.withResolvers<Response>();
    servir((url, _metodo, init) => (`${url}${init?.body}`.includes("EXT-2") ? respuesta(500, {}) : promise));
    const { result, enCache } = montar<ReturnType<typeof useAddWatchlistItem | typeof useRemoveWatchlistItem>>(
      caso.hook,
      caso.antes,
    );

    act(() => ["EXT-1", "EXT-2", "EXT-3"].forEach((id) => result.current.mutate(id)));

    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(enCache()?.map((i) => i.id_externo)).toEqual(caso.quedan);
  });

  it.each([
    { accion: "alta", hook: useAddWatchlistItem, id: "EXT-FAIL", aviso: "No se pudo seguir la licitación" },
    { accion: "baja", hook: useRemoveWatchlistItem, id: "EXT-1", aviso: "No se pudo dejar de seguir la licitación" },
  ])("si la $accion falla, la lista vuelve como estaba, se avisa y no cuenta en la métrica", async (caso) => {
    apiResponde(500, { detail: "boom" });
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
    expect(pedidas(fetchMock)).toEqual([
      "PUT /api/v1/watchlist/items/PA-S%202026%2F000058/nota",
      "PUT /api/v1/watchlist/items/EXT-1/nota",
    ]);
    expect(cuerpoEnviado(fetchMock, 1)).toEqual({ nota: "Llamar al cliente" });

    responder(respuesta(200, { nota: "Llamar al cliente" }));
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
  });

  it("una nota vacía se manda como null, que es como la API la borra", async () => {
    const fetchMock = apiResponde(200, { nota: null });
    const { result } = montar(useSetWatchlistNota);

    act(() => result.current.mutate({ idExterno: "EXT-1", nota: "   " }));

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(cuerpoEnviado(fetchMock)).toEqual({ nota: null });
  });

  it("si la API la rechaza vuelve la nota anterior, y un 404 dice por qué", async () => {
    apiResponde(404, { detail: "Favorito no encontrado." });
    const { result, enCache } = montar(useSetWatchlistNota, [{ ...ITEMS[0], nota: "anterior" }]);

    act(() => result.current.mutate({ idExterno: "EXT-1", nota: "nueva" }));

    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(enCache()?.[0].nota).toBe("anterior");
    expect(toast.error).toHaveBeenCalledWith("No se pudo guardar la nota", {
      description: "Solo puedes anotar los favoritos que sigues tú",
    });
  });
});
