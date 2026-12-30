/** El icono de «siguiendo» se pone al día solo después de alternar, también si la llamada falla. */
import { waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { useEmpresasWatchlist, useToggleEmpresaWatch } from "@/hooks/use-empresas-watchlist";
import { watchlistKeys } from "@/lib/query-keys";
import { cuerpos, invalidadasPor, lanzar, limpiar, montar, pedidas, servir } from "./entorno";
import { jsonResponse } from "./fetch-call";

const RUTA = "/api/v1/competitive/watchlist";

afterEach(limpiar);

describe("useEmpresasWatchlist", () => {
  it("expone las seguidas como un conjunto: vacío al cargar y con la misma identidad entre renders", async () => {
    const fetchMock = servir(() => ({ items: [{ empresa_id: 7 }, { empresa_id: 9 }] }));

    const { result, rerender } = montar(() => useEmpresasWatchlist());
    // Las páginas ya llaman a `watchedIds.has(...)` antes de que responda la API.
    expect(result.current.watchedIds).toEqual(new Set());
    await waitFor(() => expect(result.current.watchedIds).toEqual(new Set([7, 9])));
    expect(pedidas(fetchMock)).toEqual([`GET ${RUTA}`]);

    // Entra en dependencias de efectos: un conjunto nuevo por render los encadenaría.
    const primero = result.current.watchedIds;
    rerender();
    expect(result.current.watchedIds).toBe(primero);
  });
});

describe("useToggleEmpresaWatch", () => {
  // Siempre una lista: el perfil alterna el grupo de ids equivalentes de la matriz.
  it.each([
    [
      "seguir manda un POST por empresa con la frecuencia por defecto",
      false,
      [`POST ${RUTA}`, `POST ${RUTA}`],
      [
        { empresa_id: 7, frequency: "daily" },
        { empresa_id: 9, frequency: "daily" },
      ],
    ],
    ["dejar de seguir manda un DELETE por empresa", true, [`DELETE ${RUTA}/7`, `DELETE ${RUTA}/9`], []],
  ])("%s", async (_caso, watched, peticiones, altas) => {
    const fetchMock = servir(() => jsonResponse({ ok: true }));
    const { result } = montar(() => useToggleEmpresaWatch());

    await result.current.mutateAsync({ empresaIds: [7, 9], watched });

    expect(pedidas(fetchMock)).toEqual(peticiones);
    expect(cuerpos(fetchMock, "POST")).toEqual(altas);
  });

  it("al terminar, la lista montada se vuelve a pedir y refleja el alta", async () => {
    const seguidas: { empresa_id: number }[] = [];
    const fetchMock = servir((_url, metodo) => {
      if (metodo === "POST") seguidas.push({ empresa_id: 7 });
      return { items: seguidas };
    });
    const { result } = montar(() => ({ lista: useEmpresasWatchlist(), toggle: useToggleEmpresaWatch() }));
    await waitFor(() => expect(result.current.lista.isSuccess).toBe(true));

    await result.current.toggle.mutateAsync({ empresaIds: [7], watched: false });

    await waitFor(() => expect(result.current.lista.watchedIds).toEqual(new Set([7])));
    expect(pedidas(fetchMock, "GET")).toHaveLength(2);
  });

  it("también refresca cuando la llamada falla", async () => {
    servir(() => jsonResponse({ detail: "no se pudo" }, 500));
    const { client, result } = montar(() => useToggleEmpresaWatch());
    const alternar = lanzar(result.current, { empresaIds: [7], watched: false });

    expect(
      await invalidadasPor(client, [watchlistKeys.empresas], () => expect(alternar()).rejects.toThrow("no se pudo")),
    ).toEqual([watchlistKeys.empresas]);
  });
});
