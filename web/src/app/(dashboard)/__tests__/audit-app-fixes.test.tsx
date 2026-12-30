import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";
import type { PipelineAgendaItem } from "@/hooks/use-pursuits";
import { investigadorKeys, watchlistKeys } from "@/lib/query-keys";
import { conProveedores } from "@/test/proveedores";
import { crearQueryClientDePrueba } from "@/test/query-client";

type OpcionesGuardar = { onSuccess?: () => void };

const { apiGet, apiMutate, sesion, updatePursuit, toastSuccess } = vi.hoisted(() => ({
  apiGet: vi.fn(),
  apiMutate: vi.fn(),
  sesion: { user: null as { user_id: number; email: string } | null },
  updatePursuit: { isPending: false, mutate: vi.fn<(input: unknown, opciones?: OpcionesGuardar) => void>() },
  toastSuccess: vi.fn(),
}));
vi.mock("@/lib/api-client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api-client")>()),
  apiGet,
  apiMutate,
}));
vi.mock("@/lib/auth", () => ({ useSession: () => ({ user: sesion.user }) }));
vi.mock("@/hooks/use-seguimiento", () => ({ useSeguimiento: () => ({ alternar: vi.fn(), seguir: vi.fn() }) }));
vi.mock("@/hooks/use-pursuits", () => ({ useUpdatePursuit: () => updatePursuit }));
vi.mock("@/lib/toast", () => ({ toast: { success: toastSuccess, error: vi.fn() } }));

import {
  historialSubido,
  historyKey,
  historySubidoKey,
  loadHistory,
  marcarHistorialSubido,
  saveHistory,
} from "@/app/(dashboard)/investigador/_lib/config-storage";
import { useAjustes } from "@/app/(dashboard)/investigador/_hooks/use-ajustes";
import { useDetalleFavoritos } from "@/app/(dashboard)/detalle/_hooks/use-detalle-favoritos";
import { NextActionEditor } from "@/app/(dashboard)/mi-pipeline/_components/agenda/next-action-editor";
import { RenovacionesCartera } from "@/app/(dashboard)/mercado/_components/renovaciones/renovaciones-cartera";

beforeEach(() => {
  window.localStorage.clear();
  vi.resetAllMocks();
  updatePursuit.isPending = false;
  sesion.user = { user_id: 1, email: "ana@example.com" };
});

describe("config-storage · aislamiento por identidad de usuario", () => {
  it("aísla el historial y la marca de migración entre usuarios distintos", () => {
    expect([historyKey(1), historySubidoKey(1)]).toEqual(["search_history:1", "search_history_subido:1"]);

    saveHistory(["sap madrid", "baja temeraria"], 1);
    marcarHistorialSubido(1);
    saveHistory(["oracle andalucía"], 2);

    expect(loadHistory(1)).toEqual(["sap madrid", "baja temeraria"]);
    expect(historialSubido(1)).toBe(true);
    expect(loadHistory(2)).toEqual(["oracle andalucía"]);
    expect(historialSubido(2)).toBe(false);

    // Por correo la identidad se normaliza (espacios y mayúsculas).
    saveHistory(["s/4hana"], " Ana@Example.com ");
    expect(loadHistory("ana@example.com")).toEqual(["s/4hana"]);
    expect(loadHistory("bruno@example.com")).toEqual([]);
  });

  it("sin identidad no lee historial compartido ni escribe claves sin ámbito", () => {
    const compartida = JSON.stringify(["consulta compartida"]);
    window.localStorage.setItem("lsap:v1:search_history", compartida);
    window.localStorage.setItem("lsap:v1:search_history_subido", "true");

    for (const sinIdentidad of [undefined, null, "", "   ", Number.NaN]) {
      expect(historyKey(sinIdentidad)).toBeNull();
      expect(historySubidoKey(sinIdentidad)).toBeNull();
      expect(loadHistory(sinIdentidad)).toEqual([]);
      expect(historialSubido(sinIdentidad)).toBe(false);
      saveHistory(["intento sin identidad"], sinIdentidad);
      marcarHistorialSubido(sinIdentidad);
    }

    expect(window.localStorage).toHaveLength(2);
    expect(window.localStorage.getItem("lsap:v1:search_history")).toBe(compartida);
  });
});

describe("useDetalleFavoritos · migración segura de detalle_watchlist", () => {
  const CLAVE = "lsap:v1:detalle_watchlist";
  const pendientes = () => JSON.parse(window.localStorage.getItem(CLAVE) ?? "null");

  function montar(guardados: string[]) {
    window.localStorage.setItem(CLAVE, JSON.stringify(guardados));
    const client = crearQueryClientDePrueba();
    const invalidar = vi.spyOn(client, "invalidateQueries");
    return { ...renderHook(() => useDetalleFavoritos(), { wrapper: conProveedores(client) }), invalidar };
  }

  it("si falla la petición no pierde ningún favorito", async () => {
    apiMutate.mockRejectedValue(new Error("Fallo de red"));
    const { invalidar } = montar(["EXP-1", "EXP-2"]);

    await waitFor(() => expect(apiMutate).toHaveBeenCalledTimes(2));
    // Un turno completo, para que drene el `.then()` de `Promise.allSettled`.
    await act(() => new Promise((resolve) => setTimeout(resolve, 0)));

    expect(apiMutate).toHaveBeenCalledWith("POST", "/api/v1/watchlist/items", { id_externo: "EXP-1" });
    expect(apiMutate).toHaveBeenCalledWith("POST", "/api/v1/watchlist/items", { id_externo: "EXP-2" });
    expect(pendientes()).toEqual(["EXP-1", "EXP-2"]);
    expect(invalidar).not.toHaveBeenCalled();
  });

  it("ante un fallo parcial conserva los fallidos y quita solo los confirmados", async () => {
    apiMutate.mockImplementation((_metodo: string, _url: string, { id_externo }: { id_externo: string }) =>
      id_externo === "EXP-OK" ? Promise.resolve({ id_externo }) : Promise.reject(new Error("Error 500")),
    );
    const { invalidar } = montar(["EXP-OK", "EXP-FAIL"]);

    await waitFor(() => expect(pendientes()).toEqual(["EXP-FAIL"]));
    expect(invalidar).toHaveBeenCalledWith({ queryKey: watchlistKeys.items });
  });

  it("confirmados todos, sin repetir petición, borra la clave e invalida la caché", async () => {
    apiMutate.mockResolvedValue({ id_externo: "ok" });
    const { invalidar } = montar(["EXP-1", "EXP-2", "EXP-1"]);

    await waitFor(() => expect(pendientes()).toBeNull());
    expect(apiMutate).toHaveBeenCalledTimes(2);
    expect(invalidar).toHaveBeenCalledWith({ queryKey: watchlistKeys.items });
  });

  it("invalida la caché aunque se navegue a otra pantalla antes de que responda el servidor", async () => {
    const respuesta = Promise.withResolvers<{ id_externo: string }>();
    apiMutate.mockReturnValue(respuesta.promise);
    const { unmount, invalidar } = montar(["EXP-NAV"]);
    await waitFor(() => expect(apiMutate).toHaveBeenCalledTimes(1));

    unmount();
    respuesta.resolve({ id_externo: "EXP-NAV" });

    await waitFor(() => expect(invalidar).toHaveBeenCalledWith({ queryKey: watchlistKeys.items }));
    expect(pendientes()).toBeNull();
  });
});

describe("useAjustes · aislamiento ante cambio de sesión con mutación en vuelo", () => {
  it("no contamina al usuario B si la mutación de A resuelve tras cambiar la sesión, y no muta sin sesión", async () => {
    marcarHistorialSubido(1);
    marcarHistorialSubido(2);
    apiGet.mockResolvedValueOnce({ consultas: ["previa A"] }).mockResolvedValueOnce({ consultas: ["propia B"] });
    const mutacionA = Promise.withResolvers<{ consultas: string[] }>();
    apiMutate.mockReturnValueOnce(mutacionA.promise);

    const client = crearQueryClientDePrueba();
    const enCache = (usuario: string) => client.getQueryData([...investigadorKeys.historial, usuario]);
    const { result, rerender } = renderHook(() => useAjustes(), { wrapper: conProveedores(client) });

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

describe("NextActionEditor · edición en vuelo mientras guarda", () => {
  const campo = () => screen.getByLabelText("Editar la próxima acción a mano");
  const escribir = (value: string) => fireEvent.change(campo(), { target: { value } });
  const responderGuardado = () => act(() => updatePursuit.mutate.mock.lastCall?.[1]?.onSuccess?.());

  /** Escribe `texto` y pulsa Guardar. `pintar` monta el editor como el inspector: con `key` por versión. */
  function guardar(pursuit_id: number, texto: string) {
    const editor = (version: number, next_action: string) => (
      <NextActionEditor
        key={version}
        item={{ pursuit_id, version, next_action, next_action_due: "2026-09-10" } as PipelineAgendaItem}
      />
    );
    const { rerender } = render(editor(1, "Enviar borrador"));
    escribir(texto);
    fireEvent.click(screen.getByRole("button", { name: "Guardar" }));
    return { pintar: (version: number, accion: string) => rerender(editor(version, accion)) };
  }

  it("no pierde el texto nuevo editado mientras la mutación de guardado está pendiente", () => {
    const { pintar } = guardar(901, "Llamar al cliente");
    expect(updatePursuit.mutate).toHaveBeenCalledWith(
      { next_action: "Llamar al cliente", next_action_due: "2026-09-10", expected_version: 1 },
      expect.objectContaining({ onSuccess: expect.any(Function) }),
    );

    updatePursuit.isPending = true;
    pintar(1, "Enviar borrador");
    expect(screen.getByRole("button", { name: "Guardando…" })).toBeDisabled();
    escribir("Llamar al cliente y confirmar pliego");

    updatePursuit.isPending = false;
    responderGuardado();
    expect(toastSuccess).toHaveBeenCalledWith("Próxima acción guardada");
    expect(campo()).toHaveValue("Llamar al cliente y confirmar pliego");

    pintar(2, "Llamar al cliente");
    expect(campo()).toHaveValue("Llamar al cliente y confirmar pliego");
    expect(screen.getByText("Borrador sin guardar, recuperado")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Guardar" })).toBeEnabled();
  });

  it("conserva también el borrador si el usuario vuelve al valor original mientras guarda", () => {
    const { pintar } = guardar(902, "Cambio temporal");
    escribir("Enviar borrador");
    responderGuardado();
    pintar(2, "Cambio temporal");

    expect(campo()).toHaveValue("Enviar borrador");
    expect(screen.getByText("Borrador sin guardar, recuperado")).toBeInTheDocument();
  });

  it("limpia el borrador cuando la mutación se resuelve sin ediciones posteriores", () => {
    const { pintar } = guardar(903, "Acción guardada");
    responderGuardado();
    pintar(2, "Acción guardada");

    expect(campo()).toHaveValue("Acción guardada");
    expect(screen.queryByText("Borrador sin guardar, recuperado")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Guardar" })).toBeDisabled();
  });
});

describe("RenovacionesCartera · el resumen no afirma «Ningún contrato» mientras carga ni si falla", () => {
  const esqueleto = () => document.querySelector('[data-slot="skeleton"]');

  it("cargando", () => {
    render(<RenovacionesCartera meses="6" topCartera={[]} isLoading />);

    expect(screen.getByText("Cartera en juego por empresa")).toBeInTheDocument();
    expect(esqueleto()).toBeInTheDocument();
    expect(screen.queryByText(/Ningún contrato/)).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("con error, que además se puede reintentar", () => {
    const onRetry = vi.fn();
    render(
      <RenovacionesCartera
        meses="12"
        topCartera={[]}
        isLoading={false}
        error={new Error("Resumen no disponible")}
        onRetry={onRetry}
      />,
    );

    const alerta = screen.getByRole("alert");
    expect(alerta).toHaveTextContent("No se pudo cargar la cartera en juego");
    expect(alerta).toHaveTextContent("Resumen no disponible");
    expect(screen.queryByText(/Ningún contrato/)).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("solo lo dice cuando el resumen terminó sin error y sin datos", () => {
    render(<RenovacionesCartera meses="6" topCartera={[]} isLoading={false} error={null} />);

    expect(screen.getByRole("status")).toHaveTextContent("Ningún contrato vence en esta ventana");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(esqueleto()).not.toBeInTheDocument();
  });
});
