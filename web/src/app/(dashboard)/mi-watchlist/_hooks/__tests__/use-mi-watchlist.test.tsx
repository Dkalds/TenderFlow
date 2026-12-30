import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, renderHook, waitFor } from "@testing-library/react";
import { callMethod, callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";
import { conProveedores } from "@/test/proveedores";
import type { ApiRule } from "../watchlist-rule-types";

/** El estado de Mi Watchlist sin pintar la página. */

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));
const toast = vi.hoisted(() => ({ info: vi.fn(), error: vi.fn(), success: vi.fn() }));
// El PUT fallido avisa por el aviso global de mutaciones.
vi.mock("@/lib/toast", () => ({ toast }));
vi.mock("@/lib/analytics", () => ({ registrarEvento: vi.fn(), primeraVez: () => true }));

import { irA, router } from "@/test/navegacion-superficial";
import { useMiWatchlist } from "../use-mi-watchlist";
import { useOrganizationStore } from "@/lib/organization-store";

const REGLAS = "/api/v1/watchlist/rules";

function regla(id: number, active = true): ApiRule {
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

/** Cuerpo por URL: gana la que lleva la query exacta. */
let cuerpos: Record<string, unknown>;
let putOk = true;
const fetchMock = vi.fn(async (...call: unknown[]) => {
  const url = callUrl(call);
  if (callMethod(call) === "PUT") return jsonResponse({}, putOk ? 200 : 500);
  if (url.startsWith(`${REGLAS}/3/matches`)) return jsonResponse({ detail: "boom" }, 500);
  return jsonResponse((await (cuerpos[url] ?? cuerpos[url.split("?")[0]])) ?? {});
});

beforeEach(() => {
  vi.clearAllMocks();
  irA("/mi-watchlist");
  putOk = true;
  cuerpos = {
    [REGLAS]: { items: [regla(1), regla(2, false), regla(3)] },
    [`${REGLAS}/1/matches`]: {
      items: ["A", "B"].map((id) => ({ id_externo: id, titulo: `Expediente ${id}` })),
      total: 2,
    },
  };
  vi.stubGlobal("fetch", fetchMock);
});
afterEach(() => vi.unstubAllGlobals());

const montar = () => renderHook(() => useMiWatchlist(), { wrapper: conProveedores() });

const peticion = (metodo: string, final = "") =>
  fetchMock.mock.calls.find((c) => callMethod(c) === metodo && callUrl(c).endsWith(final));
const cuerpoDe = (metodo: string, final?: string) =>
  JSON.parse(String((peticion(metodo, final)![1] as RequestInit).body));
const coincidenciasPedidas = () => fetchMock.mock.calls.map(callUrl).filter((u) => u.includes("/matches"));

describe("useMiWatchlist", () => {
  it("al volver de la baja de correos avisa de cuántas reglas se pausaron y limpia la URL", async () => {
    irA("/mi-watchlist?baja=3");
    montar();
    await waitFor(() => expect(toast.info).toHaveBeenCalledTimes(1));
    expect(toast.info.mock.calls[0][0]).toContain("3 regla(s) en pausa");
    expect(router.replace).toHaveBeenCalledWith("/mi-watchlist", { scroll: false });
  });

  it("sin reglas que pausar lo dice en vez de inventarse un número", async () => {
    irA("/mi-watchlist?baja=0");
    montar();
    await waitFor(() => expect(toast.info).toHaveBeenCalledWith("No había reglas activas que pausar."));
  });

  it("pide coincidencias solo de las reglas activas, y una que falla no tumba a las demás", async () => {
    const { result } = montar();
    await waitFor(() => expect(result.current.combined).toBeDefined());

    expect(result.current.rules?.length).toBe(3);
    expect(result.current.activeRules.map((r) => r.id)).toEqual([1, 3]);
    expect(coincidenciasPedidas().some((u) => u.includes("/rules/2/"))).toBe(false);
    expect(result.current.combined?.map((m) => m.id_externo)).toEqual(["A", "B"]);
  });

  it("guardar la edición cierra el panel solo si el PUT fue bien", async () => {
    const { result } = montar();
    await waitFor(() => expect(result.current.rules).toBeDefined());

    act(() => result.current.setEditingRule(regla(1)));
    putOk = false;
    act(() => result.current.saveEdit(1, regla(1) as never));
    await waitFor(() => expect(result.current.savingEdit).toBe(false));
    expect(result.current.editingRule?.id).toBe(1);
    expect(toast.error).toHaveBeenCalledTimes(1);

    putOk = true;
    act(() => result.current.saveEdit(1, regla(1) as never));
    await waitFor(() => expect(result.current.editingRule).toBeNull());
  });

  it("con un equipo activo, lista, edita, borra y busca coincidencias en ese equipo", async () => {
    // La campana avisa de las reglas de la organización activa: si Mi Watchlist
    // las creara en la personal, quien tiene un equipo no se enteraría nunca (CU-29).
    const organizacion = { role: "owner", created_at: "2026-01-01T00:00:00Z" };
    cuerpos["/api/v1/organizations"] = [
      { ...organizacion, id: 3, name: "Yo", is_personal: true },
      { ...organizacion, id: 7, name: "Equipo", is_personal: false },
    ];
    cuerpos[`${REGLAS}?organization_id=7`] = { items: [regla(1)] };
    const { result } = montar();
    await waitFor(() => expect(result.current.rules?.length).toBe(1));

    act(() => result.current.updateRule(1, regla(1) as never));
    act(() => result.current.deleteRule(1));
    await waitFor(() => expect(peticion("DELETE")).toBeDefined());
    expect(cuerpoDe("PUT")).toMatchObject({ organization_id: 7 });
    expect(callUrl(peticion("DELETE")!)).toBe(`${REGLAS}/1?organization_id=7`);
    // Editar y borrar las vuelven a pedir: cambian lo que trae cada regla.
    expect(new Set(coincidenciasPedidas())).toEqual(new Set([`${REGLAS}/1/matches?limit=200&organization_id=7`]));

    act(() => result.current.nueva.form.setValue("keyword", "SAP"));
    act(() => result.current.nueva.probar());
    await waitFor(() => expect(peticion("POST", "/rules/preview")).toBeDefined());
    expect(cuerpoDe("POST", "/rules/preview")).toMatchObject({ organization_id: 7 });
    act(() => result.current.nueva.submit());
    await waitFor(() => expect(peticion("POST", "/rules")).toBeDefined());
    expect(cuerpoDe("POST", "/rules")).toMatchObject({ keyword: "SAP", organization_id: 7 });
  });

  it("mientras no se sabe la organización, «Añadir regla» espera y no crea nada", async () => {
    // Sin organización conocida el alta iría a la personal, que es otra campana.
    useOrganizationStore.setState({ activeOrganizationId: null, ultimaPorDefecto: undefined });
    cuerpos["/api/v1/organizations"] = new Promise(() => {});
    const { result } = montar();
    expect(result.current.nueva.creating).toBe(true);

    act(() => result.current.nueva.form.setValue("keyword", "SAP"));
    act(() => result.current.nueva.submit());
    await waitFor(() => expect(result.current.nueva.form.formState.isSubmitted).toBe(true));
    expect(peticion("POST")).toBeUndefined();
  });

  it("«Nueva regla» sin ningún criterio no crea nada", async () => {
    const { result } = montar();
    await waitFor(() => expect(result.current.rules).toBeDefined());

    act(() => result.current.nueva.submit());
    await waitFor(() => expect(result.current.nueva.form.formState.isSubmitted).toBe(true));
    expect(peticion("POST")).toBeUndefined();
  });

  it("basta la tecnología: la regla se llama como ella, no como su código", async () => {
    const { result } = montar();
    await waitFor(() => expect(result.current.nueva.creating).toBe(false));

    act(() => result.current.nueva.form.setValue("tecnologia", "CLOUD_INFRA"));
    act(() => result.current.nueva.submit());
    await waitFor(() => expect(peticion("POST")).toBeDefined());
    expect(cuerpoDe("POST")).toMatchObject({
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
    fetchMock.mockClear();
    cuerpos[REGLAS] = { items: [regla(1), regla(2, false)] };

    act(() => result.current.deleteRule(3));
    await waitFor(() => expect(result.current.rules).toHaveLength(2));
    await waitFor(() => expect(result.current.reglasSinRespuesta).toBe(0));
    expect(coincidenciasPedidas()).toHaveLength(1);
    expect(coincidenciasPedidas()[0]).not.toContain("/rules/3/");
  });

  it("lo descartado no vuelve a salir, y se dice cuánto falta", async () => {
    cuerpos["/api/v1/radar/dismissals"] = { ids: ["A", "Z"] };
    const { result } = montar();
    await waitFor(() => expect(result.current.descartadas).toBe(1));
    expect(result.current.combined?.map((m) => m.id_externo)).toEqual(["B"]);
  });
});
