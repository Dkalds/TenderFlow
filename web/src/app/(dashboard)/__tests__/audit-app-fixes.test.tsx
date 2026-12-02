/**
 * Tests unitarios de regresión para los arreglos de auditoría en `web/src/app/(dashboard)/`:
 *
 * 1. `config-storage.ts`: aislamiento por identidad del historial y su marca de migración.
 * 2. `useDetalleFavoritos`: conservación de `detalle_watchlist` en `localStorage` cuando
 *    falla la migración al servidor y borrado cuando todos los IDs se confirman.
 * 3. `NextActionEditor`: preservación de ediciones en vuelo mientras una mutación de guardado
 *    está pendiente, incluso tras el remontaje por nueva versión del servidor.
 * 4. `RenovacionesCartera`: estados de carga y error del resumen independientes de la lista,
 *    sin afirmar «Ningún contrato vence en esta ventana» cuando falla o carga el resumen.
 */

import * as React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { PipelineAgendaItem } from "@/hooks/use-pursuits";
import { investigadorKeys, watchlistKeys } from "@/lib/query-keys";

const apiGetMock = vi.hoisted(() => vi.fn());
const apiMutateMock = vi.hoisted(() => vi.fn());
vi.mock("@/lib/api-client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api-client")>()),
  apiGet: apiGetMock,
  apiMutate: apiMutateMock,
}));

const sesionMock = vi.hoisted(() => ({
  user: { user_id: 1, email: "ana@example.com", is_admin: false, mfa_required: false } as {
    user_id: number;
    email?: string | null;
    is_admin: boolean;
    mfa_required: boolean;
  } | null,
}));
vi.mock("@/lib/auth", () => ({
  useSession: () => ({
    user: sesionMock.user,
    isLoading: false,
    isAuthenticated: sesionMock.user !== null,
    isAdmin: false,
    error: null,
    refresh: vi.fn(),
  }),
}));

vi.mock("@/hooks/use-seguimiento", () => ({
  useSeguimiento: () => ({
    ids: new Set<string>(),
    sigue: () => false,
    alternar: vi.fn(() => true),
    seguir: vi.fn(),
    dejar: vi.fn(),
    isLoading: false,
    enVuelo: false,
  }),
}));

type UpdatePursuitMutateOptions = { onSuccess?: () => void };
type UpdatePursuitMutateInput = {
  next_action?: string | null;
  next_action_due?: string | null;
  expected_version: number;
};

const updatePursuitState = vi.hoisted(() => ({
  isPending: false,
  mutate: vi.fn<(input: UpdatePursuitMutateInput, options?: UpdatePursuitMutateOptions) => void>(),
}));
vi.mock("@/hooks/use-pursuits", () => ({
  useUpdatePursuit: () => updatePursuitState,
}));

const toastSuccessMock = vi.hoisted(() => vi.fn());
vi.mock("@/lib/toast", () => ({
  toast: {
    success: toastSuccessMock,
    error: vi.fn(),
  },
}));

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

const WATCHLIST_STORAGE_KEY = "lsap:v1:detalle_watchlist";

function agendaItem(overrides: Partial<PipelineAgendaItem> = {}): PipelineAgendaItem {
  return {
    adjudicatario: null,
    ccaa: "Madrid",
    decision: "go",
    dias_restantes: 5,
    due_date: "2026-09-10",
    due_kind: "accion",
    expediente_cerrado: false,
    importe_eur: 250000,
    kind: "tarea",
    licitacion_id: "EXP-AGENDA-1",
    next_action: "Enviar borrador",
    next_action_due: "2026-09-10",
    organo: "Ayuntamiento de Madrid",
    pursuit_id: 901,
    responsible_name: "Ana",
    responsible_user_id: 1,
    riesgo_cambio: null,
    rule_id: null,
    rule_nombre: null,
    status: "preparing",
    tarea_id: null,
    tecnologia: "SAP",
    titulo: "Mantenimiento SAP",
    urgencia: "semana",
    url: null,
    version: 1,
    ...overrides,
  };
}

function montarFavoritos() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const invalidateSpy = vi.spyOn(queryClient, "invalidateQueries");
  const wrapper = ({ children }: { children: React.ReactNode }) => (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  );
  const hook = renderHook(() => useDetalleFavoritos(), { wrapper });
  return { ...hook, queryClient, invalidateSpy };
}

beforeEach(() => {
  window.localStorage.clear();
  apiGetMock.mockReset();
  apiMutateMock.mockReset();
  toastSuccessMock.mockReset();
  updatePursuitState.isPending = false;
  updatePursuitState.mutate.mockReset();
  sesionMock.user = { user_id: 1, email: "ana@example.com", is_admin: false, mfa_required: false };
});

afterEach(() => {
  cleanup();
});

describe("config-storage · aislamiento por identidad de usuario", () => {
  it("aísla el historial y la marca de migración entre usuarios distintos", () => {
    expect(historyKey(1)).toBe("search_history:1");
    expect(historyKey(2)).toBe("search_history:2");
    expect(historySubidoKey(1)).toBe("search_history_subido:1");
    expect(historySubidoKey(2)).toBe("search_history_subido:2");

    saveHistory(["sap madrid", "baja temeraria"], 1);
    marcarHistorialSubido(1);
    saveHistory(["oracle andalucía"], 2);

    expect(loadHistory(1)).toEqual(["sap madrid", "baja temeraria"]);
    expect(historialSubido(1)).toBe(true);
    expect(loadHistory(2)).toEqual(["oracle andalucía"]);
    expect(historialSubido(2)).toBe(false);

    // Normalización de identidad por correo (trim + minúsculas) y aislamiento frente a otra cuenta.
    saveHistory(["s/4hana"], " Ana@Example.com ");
    expect(loadHistory("ana@example.com")).toEqual(["s/4hana"]);
    expect(loadHistory("bruno@example.com")).toEqual([]);
  });

  it("sin identidad no lee historial compartido ni escribe claves sin ámbito", () => {
    window.localStorage.setItem("lsap:v1:search_history", JSON.stringify(["consulta compartida"]));
    window.localStorage.setItem("lsap:v1:search_history_subido", "true");
    saveHistory(["consulta privada"], 42);
    marcarHistorialSubido(42);

    for (const sinIdentidad of [undefined, null, "", "   ", Number.NaN] as const) {
      expect(historyKey(sinIdentidad)).toBeNull();
      expect(historySubidoKey(sinIdentidad)).toBeNull();
      expect(loadHistory(sinIdentidad)).toEqual([]);
      expect(historialSubido(sinIdentidad)).toBe(false);
    }

    const clavesAntes = window.localStorage.length;
    saveHistory(["intento sin identidad"], null);
    marcarHistorialSubido(undefined);

    expect(window.localStorage.length).toBe(clavesAntes);
    expect(loadHistory(42)).toEqual(["consulta privada"]);
    expect(window.localStorage.getItem("lsap:v1:search_history")).toBe(
      JSON.stringify(["consulta compartida"]),
    );
  });
});

describe("useDetalleFavoritos · migración segura de detalle_watchlist", () => {
  it("no borra WATCHLIST_KEY de localStorage si falla la petición de migración al servidor", async () => {
    window.localStorage.setItem(WATCHLIST_STORAGE_KEY, JSON.stringify(["EXP-1", "EXP-2"]));
    apiMutateMock.mockRejectedValue(new Error("Fallo de red"));

    const { invalidateSpy } = montarFavoritos();

    await waitFor(() => expect(apiMutateMock).toHaveBeenCalledTimes(2));
    // Esperamos un turno completo para que drene el `.then()` de `Promise.allSettled`.
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });

    expect(apiMutateMock).toHaveBeenCalledWith("POST", "/api/v1/watchlist/items", { id_externo: "EXP-1" });
    expect(apiMutateMock).toHaveBeenCalledWith("POST", "/api/v1/watchlist/items", { id_externo: "EXP-2" });
    expect(JSON.parse(window.localStorage.getItem(WATCHLIST_STORAGE_KEY) ?? "[]")).toEqual(["EXP-1", "EXP-2"]);
    expect(invalidateSpy).not.toHaveBeenCalled();
  });

  it("conserva los IDs fallidos y elimina únicamente los confirmados ante fallo parcial", async () => {
    window.localStorage.setItem(WATCHLIST_STORAGE_KEY, JSON.stringify(["EXP-OK", "EXP-FAIL"]));
    apiMutateMock.mockImplementation((_method: string, _url: string, body: { id_externo: string }) =>
      body.id_externo === "EXP-OK"
        ? Promise.resolve({ id_externo: "EXP-OK" })
        : Promise.reject(new Error("Error 500")),
    );

    const { invalidateSpy } = montarFavoritos();

    await waitFor(() =>
      expect(JSON.parse(window.localStorage.getItem(WATCHLIST_STORAGE_KEY) ?? "[]")).toEqual(["EXP-FAIL"]),
    );
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: watchlistKeys.items });
  });

  it("borra WATCHLIST_KEY de localStorage e invalida la caché cuando todos los favoritos se confirman", async () => {
    window.localStorage.setItem(WATCHLIST_STORAGE_KEY, JSON.stringify(["EXP-1", "EXP-2", "EXP-1"]));
    apiMutateMock.mockResolvedValue({ id_externo: "ok" });

    const { invalidateSpy } = montarFavoritos();

    await waitFor(() => expect(window.localStorage.getItem(WATCHLIST_STORAGE_KEY)).toBeNull());
    expect(apiMutateMock).toHaveBeenCalledTimes(2);
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: watchlistKeys.items });
  });

  it("invalida watchlistKeys.items aunque el componente se desmonte antes de resolver la migración", async () => {
    window.localStorage.setItem(WATCHLIST_STORAGE_KEY, JSON.stringify(["EXP-NAV"]));
    let resolver!: (valor: { id_externo: string }) => void;
    apiMutateMock.mockReturnValue(
      new Promise<{ id_externo: string }>((resolve) => {
        resolver = resolve;
      }),
    );

    const { unmount, invalidateSpy } = montarFavoritos();
    await waitFor(() => expect(apiMutateMock).toHaveBeenCalledTimes(1));

    // El usuario navega a /mi-watchlist o /radar antes de que responda el servidor.
    unmount();
    await act(async () => {
      resolver({ id_externo: "EXP-NAV" });
      await Promise.resolve();
    });

    await waitFor(() => expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: watchlistKeys.items }));
    expect(window.localStorage.getItem(WATCHLIST_STORAGE_KEY)).toBeNull();
  });
});

describe("useAjustes · aislamiento ante cambio de sesión con mutación en vuelo", () => {
  it("no contamina al usuario B si la mutación de A resuelve tras cambiar la sesión, y no muta sin sesión", async () => {
    marcarHistorialSubido(1);
    marcarHistorialSubido(2);
    apiGetMock
      .mockResolvedValueOnce({ consultas: ["previa A"] })
      .mockResolvedValueOnce({ consultas: ["propia B"] });

    let resolverMutacionA!: (valor: { consultas: string[] }) => void;
    apiMutateMock.mockReturnValueOnce(
      new Promise<{ consultas: string[] }>((resolve) => {
        resolverMutacionA = resolve;
      }),
    );

    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const wrapper = ({ children }: { children: React.ReactNode }) => (
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    );
    const { result, rerender } = renderHook(() => useAjustes(), { wrapper });

    await waitFor(() => expect(result.current.history).toEqual(["previa A"]));
    act(() => result.current.addHistory("secreto A"));
    await waitFor(() => expect(apiMutateMock).toHaveBeenCalledTimes(1));

    // Cambia la sesión al usuario B mientras la mutación de A sigue en vuelo.
    sesionMock.user = { user_id: 2, email: "bruno@example.com", is_admin: false, mfa_required: false };
    rerender();
    await waitFor(() => expect(result.current.history).toEqual(["propia B"]));

    // Se resuelve la mutación lanzada bajo el usuario A: escribe en la clave de A, no de B.
    await act(async () => {
      resolverMutacionA({ consultas: ["secreto A", "previa A"] });
      await Promise.resolve();
    });

    await waitFor(() =>
      expect(queryClient.getQueryData([...investigadorKeys.historial, "1"])).toEqual({
        consultas: ["secreto A", "previa A"],
      }),
    );
    expect(result.current.history).toEqual(["propia B"]);
    expect(queryClient.getQueryData([...investigadorKeys.historial, "2"])).toEqual({
      consultas: ["propia B"],
    });
    expect(loadHistory(2)).toEqual(["propia B"]);

    // Sin sesión activa, `addHistory` no dispara ninguna mutación.
    sesionMock.user = null;
    rerender();
    await act(async () => {
      result.current.addHistory("sin sesión");
      await Promise.resolve();
    });
    expect(apiMutateMock).toHaveBeenCalledTimes(1);
  });
});

describe("NextActionEditor · edición en vuelo mientras guarda", () => {
  it("no pierde el texto nuevo editado mientras la mutación de guardado está pendiente", () => {
    const itemV1 = agendaItem({
      pursuit_id: 901,
      version: 1,
      next_action: "Enviar borrador",
      next_action_due: "2026-09-10",
    });

    let onSuccessPendiente: (() => void) | undefined;
    updatePursuitState.mutate.mockImplementation((_input, options) => {
      onSuccessPendiente = options?.onSuccess;
    });

    const { rerender } = render(<NextActionEditor key="901:1" item={itemV1} />);
    const campo = screen.getByLabelText("Editar la próxima acción a mano");

    fireEvent.change(campo, { target: { value: "Llamar al cliente" } });
    fireEvent.click(screen.getByRole("button", { name: "Guardar" }));

    expect(updatePursuitState.mutate).toHaveBeenCalledWith(
      {
        next_action: "Llamar al cliente",
        next_action_due: "2026-09-10",
        expected_version: 1,
      },
      expect.objectContaining({ onSuccess: expect.any(Function) }),
    );

    // La mutación sigue pendiente y el usuario continúa editando el texto.
    updatePursuitState.isPending = true;
    rerender(<NextActionEditor key="901:1" item={itemV1} />);
    expect(screen.getByRole("button", { name: "Guardando…" })).toBeDisabled();

    fireEvent.change(screen.getByLabelText("Editar la próxima acción a mano"), {
      target: { value: "Llamar al cliente y confirmar pliego" },
    });

    // La mutación anterior se resuelve con éxito.
    act(() => {
      updatePursuitState.isPending = false;
      onSuccessPendiente?.();
    });

    expect(toastSuccessMock).toHaveBeenCalledWith("Próxima acción guardada");
    expect(screen.getByLabelText("Editar la próxima acción a mano")).toHaveValue(
      "Llamar al cliente y confirmar pliego",
    );

    // El inspector remonta el editor con la nueva versión devuelta por el servidor.
    const itemV2 = agendaItem({
      ...itemV1,
      version: 2,
      next_action: "Llamar al cliente",
    });
    rerender(<NextActionEditor key="901:2" item={itemV2} />);

    expect(screen.getByLabelText("Editar la próxima acción a mano")).toHaveValue(
      "Llamar al cliente y confirmar pliego",
    );
    expect(screen.getByText("Borrador sin guardar, recuperado")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Guardar" })).toBeEnabled();
  });

  it("conserva también el borrador si el usuario vuelve al valor original mientras guarda", () => {
    const itemV1 = agendaItem({
      pursuit_id: 902,
      version: 1,
      next_action: "Enviar borrador",
      next_action_due: "2026-09-10",
    });

    let onSuccessPendiente: (() => void) | undefined;
    updatePursuitState.mutate.mockImplementation((_input, options) => {
      onSuccessPendiente = options?.onSuccess;
    });

    const { rerender } = render(<NextActionEditor key="902:1" item={itemV1} />);
    const campo = screen.getByLabelText("Editar la próxima acción a mano");

    fireEvent.change(campo, { target: { value: "Cambio temporal" } });
    fireEvent.click(screen.getByRole("button", { name: "Guardar" }));

    // Mientras guarda, el usuario vuelve al texto original del servidor.
    fireEvent.change(campo, { target: { value: "Enviar borrador" } });

    act(() => {
      onSuccessPendiente?.();
    });

    const itemV2 = agendaItem({
      ...itemV1,
      version: 2,
      next_action: "Cambio temporal",
    });
    rerender(<NextActionEditor key="902:2" item={itemV2} />);

    expect(screen.getByLabelText("Editar la próxima acción a mano")).toHaveValue("Enviar borrador");
    expect(screen.getByText("Borrador sin guardar, recuperado")).toBeInTheDocument();
  });

  it("limpia el borrador cuando la mutación se resuelve sin ediciones posteriores", () => {
    const itemV1 = agendaItem({
      pursuit_id: 903,
      version: 1,
      next_action: "Inicial",
      next_action_due: "2026-09-10",
    });

    let onSuccessPendiente: (() => void) | undefined;
    updatePursuitState.mutate.mockImplementation((_input, options) => {
      onSuccessPendiente = options?.onSuccess;
    });

    const { rerender } = render(<NextActionEditor key="903:1" item={itemV1} />);
    fireEvent.change(screen.getByLabelText("Editar la próxima acción a mano"), {
      target: { value: "Acción guardada" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Guardar" }));

    act(() => {
      onSuccessPendiente?.();
    });

    const itemV2 = agendaItem({
      ...itemV1,
      version: 2,
      next_action: "Acción guardada",
    });
    rerender(<NextActionEditor key="903:2" item={itemV2} />);

    expect(screen.getByLabelText("Editar la próxima acción a mano")).toHaveValue("Acción guardada");
    expect(screen.queryByText("Borrador sin guardar, recuperado")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Guardar" })).toBeDisabled();
  });
});

describe("RenovacionesCartera · estados de carga y error del resumen", () => {
  it("muestra estado de carga cuando carga el resumen y no afirma «Ningún contrato»", () => {
    const { container } = render(<RenovacionesCartera meses="6" topCartera={[]} isLoading={true} />);

    expect(screen.getByText("Cartera en juego por empresa")).toBeInTheDocument();
    expect(container.querySelector('[data-slot="skeleton"]')).toBeInTheDocument();
    expect(screen.queryByText(/Ningún contrato/)).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("muestra estado de error con reintento cuando falla el resumen y no afirma «Ningún contrato»", () => {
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

    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(screen.getByText("No se pudo cargar la cartera en juego")).toBeInTheDocument();
    expect(screen.getByText("Resumen no disponible")).toBeInTheDocument();
    expect(screen.queryByText(/Ningún contrato/)).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("solo muestra el estado vacío cuando el resumen terminó sin error y sin datos", () => {
    const { container } = render(
      <RenovacionesCartera meses="6" topCartera={[]} isLoading={false} error={null} />,
    );

    expect(screen.getByRole("status")).toBeInTheDocument();
    expect(screen.getByText("Ningún contrato vence en esta ventana")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(container.querySelector('[data-slot="skeleton"]')).not.toBeInTheDocument();
  });
});
