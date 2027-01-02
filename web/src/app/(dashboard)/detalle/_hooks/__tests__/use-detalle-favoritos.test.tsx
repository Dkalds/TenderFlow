/** `useDetalleFavoritos`: los favoritos que vivían en el navegador pasan a la cuenta sin perder ninguno. */
import { beforeEach, expect, it, vi } from "vitest";
import { act, renderHook, waitFor } from "@testing-library/react";
import { watchlistKeys } from "@/lib/query-keys";
import { conProveedores } from "@/test/proveedores";
import { crearQueryClientDePrueba } from "@/test/query-client";
import { escrituras, respuesta, servir } from "@/test/respuesta-api";
import { toast } from "@/lib/toast";
import { useDetalleFavoritos } from "../use-detalle-favoritos";

vi.mock("@/lib/toast", () => ({ toast: Object.assign(vi.fn(), { error: vi.fn(), success: vi.fn() }) }));

const CLAVE = "lsap:v1:detalle_watchlist";
const pendientes = () => JSON.parse(window.localStorage.getItem(CLAVE) ?? "null");
const alta = (id_externo: string) => ["POST", "/api/v1/watchlist/items", { id_externo }];

/** Monta el hook con esa lista en el navegador; `contestar` responde a cada alta. */
function montar(guardados: string[], contestar: (idExterno: string) => unknown) {
  window.localStorage.setItem(CLAVE, JSON.stringify(guardados));
  const api = servir((_url, metodo, init) =>
    metodo === "GET" ? { items: [] } : contestar(JSON.parse(String(init?.body)).id_externo),
  );
  const client = crearQueryClientDePrueba();
  const invalidar = vi.spyOn(client, "invalidateQueries");
  const { unmount } = renderHook(() => useDetalleFavoritos(), { wrapper: conProveedores(client) });
  return { unmount, invalidar, altas: () => escrituras(api) };
}

beforeEach(() => window.localStorage.clear());

it("la «S» lo dice, con el título, y «Deshacer» la devuelve a como estaba", async () => {
  const api = servir((_url, metodo, init) =>
    metodo === "POST" ? JSON.parse(String(init?.body)) : metodo === "GET" ? { items: [] } : {},
  );
  const client = crearQueryClientDePrueba();
  const { result } = renderHook(() => useDetalleFavoritos(), { wrapper: conProveedores(client) });
  // Sin la lista no se sabe si ya la seguías, y deshacer la quitaría con su nota: no se ofrece.
  act(() => result.current.toggleFavorite("EXP-0"));
  expect(toast).toHaveBeenCalledExactlyOnceWith("Añadida a seguimiento", { description: undefined });
  await waitFor(() => expect(escrituras(api)).toEqual([alta("EXP-0")]));
  await waitFor(() => expect(client.getQueryData(watchlistKeys.items)).toBeDefined());
  vi.mocked(toast).mockClear();
  api.mockClear();

  act(() => result.current.toggleFavorite("EXP-1", "Soporte SAP"));
  expect(toast).toHaveBeenCalledExactlyOnceWith(
    "Añadida a seguimiento",
    expect.objectContaining({ description: "Soporte SAP" }),
  );
  await waitFor(() => expect(escrituras(api)).toEqual([alta("EXP-1")]));

  const { action } = vi.mocked(toast).mock.calls[0][1] as unknown as { action: { onClick: () => void } };
  act(() => action.onClick());
  await waitFor(() => expect(escrituras(api)).toHaveLength(2));
  expect(escrituras(api)[1].slice(0, 2)).toEqual(["DELETE", "/api/v1/watchlist/items/EXP-1"]);
});

it("si falla la petición no pierde ningún favorito", async () => {
  const { altas, invalidar } = montar(["EXP-1", "EXP-2"], () => {
    throw new Error("Fallo de red");
  });

  await waitFor(() => expect(altas()).toEqual([alta("EXP-1"), alta("EXP-2")]));
  // Un turno completo, para que drene el `.then()` de `Promise.allSettled`.
  await act(() => new Promise((resolve) => setTimeout(resolve, 0)));

  expect(pendientes()).toEqual(["EXP-1", "EXP-2"]);
  expect(invalidar).not.toHaveBeenCalled();
});

it("ante un fallo parcial conserva los fallidos y quita solo los confirmados", async () => {
  const { invalidar } = montar(["EXP-OK", "EXP-FAIL"], (id_externo) =>
    id_externo === "EXP-OK" ? { id_externo } : respuesta(500, {}),
  );

  await waitFor(() => expect(pendientes()).toEqual(["EXP-FAIL"]));
  expect(invalidar).toHaveBeenCalledWith({ queryKey: watchlistKeys.items });
});

it("confirmados todos, sin repetir petición, borra la clave e invalida la caché", async () => {
  const { altas, invalidar } = montar(["EXP-1", "EXP-2", "EXP-1"], (id_externo) => ({ id_externo }));

  await waitFor(() => expect(pendientes()).toBeNull());
  expect(altas()).toEqual([alta("EXP-1"), alta("EXP-2")]);
  expect(invalidar).toHaveBeenCalledWith({ queryKey: watchlistKeys.items });
});

it("invalida la caché aunque se navegue a otra pantalla antes de que responda el servidor", async () => {
  const servidor = Promise.withResolvers<{ id_externo: string }>();
  const { altas, unmount, invalidar } = montar(["EXP-NAV"], () => servidor.promise);
  await waitFor(() => expect(altas()).toHaveLength(1));

  unmount();
  servidor.resolve({ id_externo: "EXP-NAV" });

  await waitFor(() => expect(invalidar).toHaveBeenCalledWith({ queryKey: watchlistKeys.items }));
  expect(pendientes()).toBeNull();
});
