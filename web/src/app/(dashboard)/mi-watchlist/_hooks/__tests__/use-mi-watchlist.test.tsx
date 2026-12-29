import * as React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, renderHook, waitFor } from "@testing-library/react";
import { QueryClientProvider } from "@tanstack/react-query";
import { callMethod, callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";
import { crearQueryClientDePrueba } from "@/test/query-client";
import type { ApiRule, MatchItem } from "../watchlist-rule-types";

/**
 * El estado de Mi Watchlist sin pintar la página: el aviso de la baja de
 * correos, qué coincidencias se piden (solo de reglas activas, y una regla que
 * falla no se lleva a las demás) y que editar solo cierra el panel si el PUT
 * fue bien.
 */

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

const toastInfo = vi.fn();
const toastError = vi.fn();
vi.mock("@/lib/toast", () => ({
  toast: Object.assign(vi.fn(), {
    info: (...a: unknown[]) => toastInfo(...a),
    // El PUT fallido avisa por el aviso global de mutaciones.
    error: (...a: unknown[]) => toastError(...a),
    success: vi.fn(),
  }),
}));
vi.mock("@/lib/analytics", () => ({ registrarEvento: vi.fn(), primeraVez: () => true }));

import { irA, router } from "@/test/navegacion-superficial";
import { useMiWatchlist } from "../use-mi-watchlist";
import { useOrganizationStore } from "@/lib/organization-store";

function regla(id: number, active: boolean): ApiRule {
  return {
    id,
    nombre: `Regla ${id}`,
    keyword: "sap",
    cpv: null,
    min_importe: null,
    ccaa: null,
    frequency: "daily",
    active,
    match_count: 0,
    email: null,
    visibility: "private",
  } as ApiRule;
}

function coincidencia(id: string): MatchItem {
  return {
    id_externo: id,
    titulo: `Expediente ${id}`,
    ccaa: null,
    cpv: null,
    estado: null,
    fecha_publicacion: null,
    fecha_limite: null,
    importe: null,
    organo_contratacion: null,
    url: null,
  };
}

let fetchMock: ReturnType<typeof vi.fn>;
let putOk = true;

beforeEach(() => {
  vi.clearAllMocks();
  irA("/mi-watchlist");
  putOk = true;
  fetchMock = vi.fn().mockImplementation((...call: unknown[]) => {
    const url = callUrl(call);
    const metodo = callMethod(call);
    if (metodo === "PUT") return Promise.resolve(jsonResponse({}, putOk ? 200 : 500));
    if (url === "/api/v1/watchlist/rules") {
      return Promise.resolve(jsonResponse({ items: [regla(1, true), regla(2, false), regla(3, true)] }));
    }
    if (url.startsWith("/api/v1/watchlist/rules/1/matches")) {
      return Promise.resolve(jsonResponse({ items: [coincidencia("A"), coincidencia("B")], total: 2 }));
    }
    if (url.startsWith("/api/v1/watchlist/rules/3/matches")) {
      return Promise.resolve(jsonResponse({ detail: "boom" }, 500));
    }
    return Promise.resolve(jsonResponse({}));
  });
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

function montar() {
  const client = crearQueryClientDePrueba();
  const wrapper = ({ children }: { children: React.ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  return renderHook(() => useMiWatchlist(), { wrapper });
}

describe("useMiWatchlist", () => {
  it("al volver de la baja de correos avisa de cuántas reglas se pausaron y limpia la URL", async () => {
    irA("/mi-watchlist?baja=3");
    montar();
    await waitFor(() => expect(toastInfo).toHaveBeenCalledTimes(1));
    expect(toastInfo.mock.calls[0][0]).toContain("3 regla(s) en pausa");
    expect(router.replace).toHaveBeenCalledWith("/mi-watchlist", { scroll: false });
  });

  it("sin reglas que pausar lo dice en vez de inventarse un número", async () => {
    irA("/mi-watchlist?baja=0");
    montar();
    await waitFor(() => expect(toastInfo).toHaveBeenCalledWith("No había reglas activas que pausar."));
  });

  it("pide coincidencias solo de las reglas activas, y una que falla no tumba a las demás", async () => {
    const { result } = montar();
    await waitFor(() => expect(result.current.combined).toBeDefined());

    expect(result.current.rules?.length).toBe(3);
    expect(result.current.activeRules.map((r) => r.id)).toEqual([1, 3]);
    const pedidas = fetchMock.mock.calls.map((c) => callUrl(c)).filter((u) => u.includes("/matches"));
    expect(pedidas.some((u) => u.includes("/rules/2/"))).toBe(false);
    expect(result.current.combined?.map((m) => m.id_externo)).toEqual(["A", "B"]);
  });

  it("guardar la edición cierra el panel solo si el PUT fue bien", async () => {
    const { result } = montar();
    await waitFor(() => expect(result.current.rules).toBeDefined());
    const cuerpo = { ...regla(1, true) } as never;

    act(() => result.current.setEditingRule(regla(1, true)));
    putOk = false;
    act(() => result.current.saveEdit(1, cuerpo));
    await waitFor(() => expect(result.current.savingEdit).toBe(false));
    expect(result.current.editingRule?.id).toBe(1);
    expect(toastError).toHaveBeenCalledTimes(1);

    putOk = true;
    act(() => result.current.saveEdit(1, cuerpo));
    await waitFor(() => expect(result.current.editingRule).toBeNull());
  });

  it("con un equipo activo, lista, edita, borra y busca coincidencias en ese equipo", async () => {
    // La campana avisa de las reglas de la organización activa: si Mi Watchlist
    // las creara en la personal, quien tiene un equipo no se enteraría nunca (CU-29).
    const comoSiempre = fetchMock.getMockImplementation() as (...call: unknown[]) => Promise<Response>;
    fetchMock.mockImplementation((...call: unknown[]) => {
      const url = callUrl(call);
      if (url === "/api/v1/organizations") {
        return Promise.resolve(
          jsonResponse([
            { id: 3, name: "Yo", is_personal: true, role: "owner", created_at: "2026-01-01T00:00:00Z" },
            { id: 7, name: "Equipo", is_personal: false, role: "owner", created_at: "2026-01-01T00:00:00Z" },
          ]),
        );
      }
      if (url === "/api/v1/watchlist/rules?organization_id=7") {
        return Promise.resolve(jsonResponse({ items: [regla(1, true)] }));
      }
      return comoSiempre(...call);
    });
    const { result } = montar();
    await waitFor(() => expect(result.current.rules?.length).toBe(1));

    act(() => result.current.updateRule(1, { ...regla(1, true) } as never));
    act(() => result.current.deleteRule(1));
    await waitFor(() => expect(fetchMock.mock.calls.some((c) => callMethod(c) === "DELETE")).toBe(true));

    const put = fetchMock.mock.calls.find((c) => callMethod(c) === "PUT")!;
    expect(JSON.parse(String((put[1] as RequestInit).body))).toMatchObject({ organization_id: 7 });
    const borrado = fetchMock.mock.calls.find((c) => callMethod(c) === "DELETE")!;
    expect(callUrl(borrado)).toBe("/api/v1/watchlist/rules/1?organization_id=7");
    const coincidencias = fetchMock.mock.calls.map((c) => callUrl(c)).filter((u) => u.includes("/matches"));
    // Editar y borrar las vuelven a pedir: cambian lo que trae cada regla.
    expect(new Set(coincidencias)).toEqual(new Set(["/api/v1/watchlist/rules/1/matches?limit=200&organization_id=7"]));

    // El alta desde «Nueva regla», que es lo que hace la persona.
    act(() => result.current.nueva.form.setValue("keyword", "SAP"));
    act(() => result.current.nueva.probar());
    const previa = () => fetchMock.mock.calls.find((c) => callUrl(c).endsWith("/rules/preview"));
    await waitFor(() => expect(previa()).toBeDefined());
    expect(JSON.parse(String((previa()![1] as RequestInit).body))).toMatchObject({ organization_id: 7 });
    act(() => result.current.nueva.submit());
    const creacion = () => fetchMock.mock.calls.find((c) => callMethod(c) === "POST" && callUrl(c).endsWith("/rules"));
    await waitFor(() => expect(creacion()).toBeDefined());
    const alta = creacion()!;
    expect(JSON.parse(String((alta[1] as RequestInit).body))).toMatchObject({ keyword: "SAP", organization_id: 7 });
  });

  it("mientras no se sabe la organización, «Añadir regla» espera y no crea nada", async () => {
    // Sin organización conocida el alta iría a la personal, que es otra campana.
    useOrganizationStore.setState({ activeOrganizationId: null, ultimaPorDefecto: undefined });
    const comoSiempre = fetchMock.getMockImplementation() as (...call: unknown[]) => Promise<Response>;
    fetchMock.mockImplementation((...call: unknown[]) =>
      callUrl(call) === "/api/v1/organizations" ? new Promise<Response>(() => {}) : comoSiempre(...call),
    );
    const { result } = montar();
    expect(result.current.nueva.creating).toBe(true);

    act(() => result.current.nueva.form.setValue("keyword", "SAP"));
    act(() => result.current.nueva.submit());
    await waitFor(() => expect(result.current.nueva.form.formState.isSubmitted).toBe(true));
    expect(fetchMock.mock.calls.some((c) => callMethod(c) === "POST")).toBe(false);
  });

  it("«Nueva regla» sin ningún criterio no crea nada", async () => {
    const { result } = montar();
    await waitFor(() => expect(result.current.rules).toBeDefined());

    act(() => result.current.nueva.submit());
    await waitFor(() => expect(result.current.nueva.form.formState.isSubmitted).toBe(true));
    expect(fetchMock.mock.calls.some((c) => callMethod(c) === "POST")).toBe(false);
  });

  it("basta la tecnología: la regla se llama como ella, no como su código", async () => {
    const { result } = montar();
    await waitFor(() => expect(result.current.nueva.creating).toBe(false));

    act(() => result.current.nueva.form.setValue("tecnologia", "CLOUD_INFRA"));
    act(() => result.current.nueva.submit());
    await waitFor(() => expect(fetchMock.mock.calls.some((c) => callMethod(c) === "POST")).toBe(true));
    const alta = fetchMock.mock.calls.find((c) => callMethod(c) === "POST")!;
    expect(JSON.parse(String((alta[1] as RequestInit).body))).toMatchObject({
      nombre: "Infraestructura, cloud y redes",
      keyword: null,
      tecnologia: "CLOUD_INFRA",
    });
  });

  it("la pestaña sale de la URL y cambiarla la deja escrita sin navegar", async () => {
    irA("/mi-watchlist?tab=favoritos&ver=X");
    const { result } = montar();
    expect(result.current.tab).toBe("favoritos");

    act(() => result.current.setTab("reglas"));
    expect(result.current.tab).toBe("reglas");
    expect(window.location.search).toBe("?ver=X");
    act(() => result.current.setTab("favoritos"));
    expect(window.location.search).toBe("?ver=X&tab=favoritos");
    expect(router.push).not.toHaveBeenCalled();
    expect(router.replace).not.toHaveBeenCalled();
  });

  it("el alta nace plegada con reglas y abierta sin ellas o con un prefill", async () => {
    const conReglas = montar();
    await waitFor(() => expect(conReglas.result.current.rules).toBeDefined());
    expect(conReglas.result.current.formOpen).toBe(false);
    conReglas.unmount();

    irA(`/mi-watchlist?prefill=${encodeURIComponent('{"q":"SAP"}')}`);
    expect(montar().result.current.formOpen).toBe(true);
  });

  it("borrar una regla no vuelve a pedir sus coincidencias: su 404 salía como fallo", async () => {
    const { result } = montar();
    await waitFor(() => expect(result.current.combined).toBeDefined());
    const responder = fetchMock.getMockImplementation() as (...call: unknown[]) => Promise<unknown>;
    fetchMock.mockClear();
    fetchMock.mockImplementation((...call: unknown[]) =>
      callUrl(call) === "/api/v1/watchlist/rules"
        ? Promise.resolve(jsonResponse({ items: [regla(1, true), regla(2, false)] }))
        : responder(...call),
    );

    act(() => result.current.deleteRule(3));
    await waitFor(() => expect(result.current.rules).toHaveLength(2));
    await waitFor(() => expect(result.current.reglasSinRespuesta).toBe(0));
    const pedidas = fetchMock.mock.calls.map((c) => callUrl(c)).filter((u) => u.includes("/matches"));
    expect(pedidas.filter((u) => u.includes("/rules/3/"))).toEqual([]);
    expect(pedidas).toHaveLength(1);
  });

  it("lo descartado no vuelve a salir, y se dice cuánto falta", async () => {
    const comoSiempre = fetchMock.getMockImplementation() as (...call: unknown[]) => Promise<Response>;
    fetchMock.mockImplementation((...call: unknown[]) =>
      callUrl(call).includes("/radar/dismissals")
        ? Promise.resolve(jsonResponse({ ids: ["A", "Z"] }))
        : comoSiempre(...call),
    );
    const { result } = montar();
    await waitFor(() => expect(result.current.descartadas).toBe(1));
    expect(result.current.combined?.map((m) => m.id_externo)).toEqual(["B"]);
  });
});
