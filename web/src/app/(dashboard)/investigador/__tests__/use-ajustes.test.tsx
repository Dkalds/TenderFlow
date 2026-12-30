/** `useAjustes`: las consultas recientes son de la cuenta; el navegador solo las cachea. */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, renderHook, waitFor } from "@testing-library/react";
import { investigadorKeys } from "@/lib/query-keys";
import { conProveedores } from "@/test/proveedores";
import { crearQueryClientDePrueba } from "@/test/query-client";

const { apiGet, apiMutate, sesion } = vi.hoisted(() => ({
  apiGet: vi.fn(),
  apiMutate: vi.fn(),
  sesion: { user: null as { user_id: number; email: string } | null },
}));
vi.mock("@/lib/api-client", async (original) => ({
  ...(await original<typeof import("@/lib/api-client")>()),
  apiGet,
  apiMutate,
}));
vi.mock("@/lib/auth", () => ({ useSession: () => ({ user: sesion.user }) }));

import { arriba, useAjustes } from "../_hooks/use-ajustes";
import { loadHistory, marcarHistorialSubido } from "../_lib/config-storage";

const CACHE = "lsap:v1:search_history:1";
const SUBIDO = "lsap:v1:search_history_subido:1";

const montar = (client = crearQueryClientDePrueba()) =>
  renderHook(() => useAjustes(), { wrapper: conProveedores(client) });
const guardar = (clave: string, valor: unknown) => window.localStorage.setItem(clave, JSON.stringify(valor));

beforeEach(() => {
  window.localStorage.clear();
  apiGet.mockReset().mockResolvedValue({ consultas: [] });
  apiMutate.mockReset();
  sesion.user = { user_id: 1, email: "ana@example.com" };
});

it("arriba sube la consulta sin repetirla y respeta el tope", () => {
  expect(arriba("b", ["a", "b", "c"])).toEqual(["b", "a", "c"]);
  const llena = Array.from({ length: 10 }, (_, i) => `c${i}`);
  expect(arriba("nueva", llena)).toHaveLength(10);
});

describe("useAjustes · consultas recientes", () => {
  it("manda la lista de la cuenta y la deja en la caché", async () => {
    guardar(CACHE, ["de este navegador"]);
    guardar(SUBIDO, true);
    apiGet.mockResolvedValue({ consultas: ["de la cuenta"] });
    const { result } = montar();

    await waitFor(() => expect(result.current.history).toEqual(["de la cuenta"]));
    expect(apiGet).toHaveBeenCalledWith("/api/v1/me/consultas-recientes");
    expect(JSON.parse(window.localStorage.getItem(CACHE) ?? "[]")).toEqual(["de la cuenta"]);
  });

  it("si la API no responde se queda la caché", async () => {
    guardar(CACHE, ["de este navegador"]);
    apiGet.mockRejectedValue(new Error("caída"));
    const { result } = montar();

    await waitFor(() => expect(result.current.lista).toBe(true));
    expect(result.current.history).toEqual(["de este navegador"]);
  });

  it("antes de que responda la cuenta, apuntar se suma a la caché y no cambia la función", () => {
    guardar(CACHE, ["de este navegador"]);
    apiGet.mockReturnValue(new Promise(() => {}));
    apiMutate.mockReturnValue(new Promise(() => {}));
    const { result, rerender } = montar();
    const { addHistory } = result.current;

    act(() => addHistory("x"));
    rerender();

    expect(result.current.history).toEqual(["x", "de este navegador"]);
    expect(result.current.addHistory).toBe(addHistory);
  });

  it("apuntar se ve al momento y va a la API", async () => {
    guardar(SUBIDO, true);
    apiGet.mockResolvedValue({ consultas: ["anterior"] });
    apiMutate.mockResolvedValue({ consultas: ["baja temeraria", "anterior"] });
    const { result } = montar();
    await waitFor(() => expect(result.current.history).toEqual(["anterior"]));

    act(() => result.current.addHistory("baja temeraria"));

    expect(result.current.history).toEqual(["baja temeraria", "anterior"]);
    await waitFor(() =>
      expect(apiMutate).toHaveBeenCalledWith("POST", "/api/v1/me/consultas-recientes", {
        consulta: "baja temeraria",
      }),
    );
  });

  it("la primera vez sube lo de este navegador, de la más antigua a la más reciente", async () => {
    guardar(CACHE, ["reciente", "antigua"]);
    apiMutate
      .mockResolvedValueOnce({ consultas: ["antigua"] })
      .mockResolvedValueOnce({ consultas: ["reciente", "antigua"] });
    const { result } = montar();

    await waitFor(() => expect(apiMutate).toHaveBeenCalledTimes(2));
    expect(apiMutate.mock.calls.map((c) => c[2])).toEqual([{ consulta: "antigua" }, { consulta: "reciente" }]);
    await waitFor(() => expect(window.localStorage.getItem(SUBIDO)).toBe("true"));
    expect(result.current.history).toEqual(["reciente", "antigua"]);
  });

  it("no la vuelve a subir si ya se subió", async () => {
    guardar(CACHE, ["vieja"]);
    guardar(SUBIDO, true);
    const { result } = montar();

    await waitFor(() => expect(result.current.history).toEqual([]));
    expect(apiMutate).not.toHaveBeenCalled();
  });

  it("lo que apunta A y se confirma tras cambiar la sesión no contamina a B, y sin sesión no se apunta", async () => {
    marcarHistorialSubido(1);
    marcarHistorialSubido(2);
    apiGet.mockResolvedValueOnce({ consultas: ["previa A"] }).mockResolvedValueOnce({ consultas: ["propia B"] });
    const mutacionA = Promise.withResolvers<{ consultas: string[] }>();
    apiMutate.mockReturnValueOnce(mutacionA.promise);

    const client = crearQueryClientDePrueba();
    const enCache = (usuario: string) => client.getQueryData([...investigadorKeys.historial, usuario]);
    const { result, rerender } = montar(client);

    await waitFor(() => expect(result.current.history).toEqual(["previa A"]));
    act(() => result.current.addHistory("secreto A"));
    await waitFor(() => expect(apiMutate).toHaveBeenCalledTimes(1));

    sesion.user = { user_id: 2, email: "bruno@example.com" };
    rerender();
    await waitFor(() => expect(result.current.history).toEqual(["propia B"]));

    // La respuesta trae algo que la escritura optimista no puso: así se ve que llegó.
    mutacionA.resolve({ consultas: ["secreto A", "previa A", "del servidor"] });
    await waitFor(() => expect(enCache("1")).toEqual({ consultas: ["secreto A", "previa A", "del servidor"] }));
    expect(result.current.history).toEqual(["propia B"]);
    expect(enCache("2")).toEqual({ consultas: ["propia B"] });
    expect(loadHistory(2)).toEqual(["propia B"]);

    sesion.user = null;
    rerender();
    await act(async () => result.current.addHistory("sin sesión"));
    expect(apiMutate).toHaveBeenCalledTimes(1);
  });
});
