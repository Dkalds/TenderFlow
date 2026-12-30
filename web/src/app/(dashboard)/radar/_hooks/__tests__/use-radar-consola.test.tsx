import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import { type OnUrlUpdateFunction, withNuqsTestingAdapter } from "nuqs/adapters/testing";
import type { RadarTender } from "@/hooks/use-radar";
import { getJSON, setJSON } from "@/lib/storage";

/**
 * `useRadarConsola` sin árbol de render. El suite de `radar/__tests__/page.test.tsx`
 * prueba las acciones a través de la pantalla con `useFilters` doblado; aquí el
 * ámbito es el **real** (nuqs leyendo la URL) y se fija lo que la pantalla no
 * deja ver fácil: qué tecnología llega al ranking, los contadores de cada
 * bandeja, el orden, el recorte del índice activo y el sello de última visita.
 * Los hooks de datos se doblan: su contrato HTTP lo prueban
 * `hooks/__tests__/use-radar.test.tsx` y el prefetch del Radar.
 */

const push = vi.fn();
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push }),
  useSearchParams: () => new URLSearchParams(),
}));

const toastCall = vi.fn();
const toastSuccess = vi.fn();
const toastError = vi.fn();
vi.mock("@/lib/toast", () => {
  const toast = (...a: unknown[]) => toastCall(...a);
  toast.success = (...a: unknown[]) => toastSuccess(...a);
  toast.error = (...a: unknown[]) => toastError(...a);
  return { toast };
});

const estado = vi.hoisted(() => ({
  items: [] as RadarTender[],
  descartadas: [] as string[],
  seguidas: [] as string[],
  // Seguidas que no entran en el top-24 del ranking: sólo llegan por `ids=`.
  fueraDelRanking: [] as RadarTender[],
  proximasTotal: 3 as number | null,
  tecnologiaPedida: undefined as string | null | undefined,
  descartadasPedidas: undefined as { ids: string[]; enabled: boolean } | undefined,
}));

const dismissMutate = vi.fn();
const restoreMutate = vi.fn();
vi.mock("@/hooks/use-radar", () => ({
  useRadar: (tecnologia: string | null) => {
    estado.tecnologiaPedida = tecnologia;
    return { data: { items: estado.items, signals: null }, isLoading: false, error: null, refetch: vi.fn() };
  },
  useRadarDismissals: () => ({ data: estado.descartadas }),
  useRadarDismissedTenders: (ids: string[], enabled: boolean) => {
    estado.descartadasPedidas = { ids, enabled };
    return {
      items: enabled ? estado.items.filter((t) => ids.includes(t.id_externo)) : [],
      isLoading: false,
    };
  },
  useRadarFollowedTenders: (ids: string[], enabled: boolean) => ({
    items: enabled ? [...estado.items, ...estado.fueraDelRanking].filter((t) => ids.includes(t.id_externo)) : [],
    isLoading: false,
  }),
  useDismissRadarTender: () => ({ mutate: dismissMutate }),
  useRestoreRadarTender: () => ({ mutate: restoreMutate }),
  esBandaConocida: (valor: unknown) => valor === "Caliente" || valor === "Tibia",
}));

const addWatchlist = vi.fn();
const removeWatchlist = vi.fn();
vi.mock("@/hooks/use-watchlist-items", () => ({
  useWatchlistItems: () => ({ data: estado.seguidas.map((id_externo) => ({ id_externo })) }),
  useAddWatchlistItem: () => ({ mutate: addWatchlist }),
  useRemoveWatchlistItem: () => ({ mutate: removeWatchlist }),
}));
// `useSeguimiento` instancia también las fuentes de empresas, de cuentas y de
// `follows` (deshabilitadas para una licitación). Sin `QueryClient` en este
// test, van en blanco: lo que se prueba es que el Radar sigue por los favoritos.
vi.mock("@/hooks/use-empresas-watchlist", () => ({
  useEmpresasWatchlist: () => ({ watchedIds: new Set<number>(), isLoading: false }),
  useToggleEmpresaWatch: () => ({ mutate: vi.fn(), isPending: false }),
}));
vi.mock("@/hooks/use-seguir-cuenta", () => ({
  useCuentaDeOrgano: () => ({ data: undefined, isPending: false }),
  useSeguirCuenta: () => ({ mutate: vi.fn(), isPending: false }),
  useDejarDeSeguirOrgano: () => ({ mutate: vi.fn(), isPending: false }),
}));
vi.mock("@/hooks/use-follows", () => ({
  useFollows: () => ({ data: undefined, isLoading: false }),
  useSeguir: () => ({ mutate: vi.fn(), isPending: false }),
  useDejarDeSeguir: () => ({ mutate: vi.fn(), isPending: false }),
}));

const createPursuit = vi.fn();
// El aviso de error es el global de mutaciones con el `meta` del hook (D6).
const useCreatePursuitMock = vi.fn((_meta?: unknown) => ({ mutateAsync: createPursuit, isPending: false }));
vi.mock("@/hooks/use-pursuits", () => ({
  useCreatePursuit: (meta?: unknown) => useCreatePursuitMock(meta),
}));

const setActiveOrganizationId = vi.fn();
vi.mock("@/hooks/use-organization", () => ({
  useOrganizationStore: (selector: (s: unknown) => unknown) => selector({ setActiveOrganizationId }),
}));
// F1.6 — etiquetas de favorito por `id_externo`; el filtro sólo las pide puesto.
const etiquetasPorObjeto: Record<string, { id: number; nombre: string; color: string }[]> = {};
vi.mock("@/hooks/use-etiquetas", () => ({
  useEtiquetas: () => ({ data: [] }),
  useEtiquetasDe: (_tipo: string, ids: readonly string[]) => ({
    data: ids.length > 0 ? etiquetasPorObjeto : undefined,
    isLoading: false,
  }),
}));

vi.mock("../use-radar-proximas", () => ({
  useRadarProximas: () => ({
    items: [],
    total: estado.proximasTotal,
    conFechaPrevista: null,
    estados: [],
    truncadas: 0,
    isLoading: false,
    error: null,
    refetch: vi.fn(),
  }),
}));

import { useRadarConsola } from "../use-radar-consola";

function tender(id: string, overrides: Partial<RadarTender> = {}): RadarTender {
  return {
    id_externo: id,
    titulo: `Licitación ${id}`,
    score: 50,
    band: "Tibia",
    importe: 1000,
    fecha_limite: null,
    ...overrides,
  } as RadarTender;
}

function montar(search = "") {
  return renderHook(() => useRadarConsola(), { wrapper: withNuqsTestingAdapter({ searchParams: search }) });
}

const DIA = 86_400_000;
const enDias = (n: number) => new Date(Date.now() + n * DIA).toISOString();

beforeEach(() => {
  estado.items = [
    tender("A", { score: 60, importe: 10, fecha_limite: enDias(20) }),
    tender("B", { score: 90, importe: 30, fecha_limite: null }),
    tender("C", { score: 75, importe: 20, fecha_limite: enDias(2) }),
    tender("D", { score: 10, importe: 99 }),
  ];
  estado.descartadas = ["D"];
  estado.seguidas = ["C"];
  estado.fueraDelRanking = [];
  estado.proximasTotal = 3;
  localStorage.clear();
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("useRadarConsola", () => {
  it("el ranking se pide con la primera tecnología del ámbito de la URL", () => {
    montar("?tecnologia=SAP,Oracle&ccaa=MD");
    expect(estado.tecnologiaPedida).toBe("SAP");
  });

  it("sin tecnología en el ámbito el ranking es el global", () => {
    montar("?ccaa=MD");
    expect(estado.tecnologiaPedida).toBeNull();
  });

  it("cuenta cada bandeja: la bandeja excluye descartadas y seguidas", () => {
    const { result } = montar();
    expect(result.current.counts).toEqual({
      bandeja: 2,
      proximas: 3,
      siguiendo: 1,
      descartadas: 1,
      todas: 4,
    });
    expect(result.current.rows.map((r) => r.id_externo)).toEqual(["B", "A"]);
  });

  it("«Próximas» sin dato dice null, no cero", () => {
    estado.proximasTotal = null;
    const { result } = montar();
    expect(result.current.counts.proximas).toBeNull();
  });

  it("ordena por plazo (sin plazo al final) y por importe", () => {
    const { result } = montar();
    act(() => result.current.setSegment("todas"));
    expect(result.current.rows.map((r) => r.id_externo)).toEqual(["B", "C", "A"]);

    act(() => result.current.setSort("plazo"));
    expect(result.current.rows.map((r) => r.id_externo)).toEqual(["C", "A", "B"]);

    act(() => result.current.setSort("importe"));
    expect(result.current.rows.map((r) => r.id_externo)).toEqual(["B", "C", "A"]);
  });

  it("cambiar de bandeja vuelve a la primera fila, y el índice activo nunca se sale", () => {
    const { result } = montar();
    act(() => result.current.setSelected(1));
    expect(result.current.active?.id_externo).toBe("A");

    act(() => result.current.setSegment("siguiendo"));
    expect(result.current.activeIndex).toBe(0);
    expect(result.current.rows.map((r) => r.id_externo)).toEqual(["C"]);

    act(() => result.current.setSelected(7));
    expect(result.current.activeIndex).toBe(0);
    expect(result.current.active?.id_externo).toBe("C");
  });

  describe("al volver de otra pantalla", () => {
    /** Monta con historial: `url()` es la query que quedaría al irse. */
    function montarConUrl(search = "") {
      const onUrlUpdate = vi.fn<OnUrlUpdateFunction>();
      const vista = renderHook(() => useRadarConsola(), {
        wrapper: withNuqsTestingAdapter({ searchParams: search, onUrlUpdate, hasMemory: true }),
      });
      return { ...vista, url: () => onUrlUpdate.mock.lastCall?.[0].queryString ?? search };
    }

    it("CU-10: conserva la bandeja, el orden, los elegibles y la fila", async () => {
      const ida = montarConUrl();
      act(() => ida.result.current.setSegment("todas"));
      act(() => ida.result.current.setSort("importe"));
      act(() => ida.result.current.setSoloElegibles(true));
      act(() => ida.result.current.setSelected(2));
      expect(ida.result.current.active?.id_externo).toBe("A");
      await waitFor(() => expect(ida.url()).toContain("fila=A"));
      ida.unmount();

      const vuelta = montarConUrl(ida.url());
      expect(vuelta.result.current).toMatchObject({ segment: "todas", sort: "importe", soloElegibles: true });
      expect(vuelta.result.current.active?.id_externo).toBe("A");
    });

    it("encuentra la fila aunque la lista haya cambiado de orden", () => {
      estado.items = [tender("NUEVA", { score: 99 }), ...estado.items];
      const { result } = montarConUrl("?fila=A");
      expect(result.current.activeIndex).toBe(2);
      expect(result.current.active?.id_externo).toBe("A");
    });

    it("si la fila ya no está, guarda la que ocupa su sitio", async () => {
      const { result, rerender, url } = montarConUrl("?bandeja=todas&fila=C");
      expect(result.current.activeIndex).toBe(1);
      estado.descartadas = ["D", "C"];
      rerender();
      expect(result.current.active?.id_externo).toBe("A");
      await waitFor(() => expect(url()).toContain("fila=A"));
    });

    it("sin tocar nada, la URL se queda limpia", async () => {
      const { url } = montarConUrl();
      await new Promise((resolver) => setTimeout(resolver, 100));
      expect(url()).toBe("");
    });
  });

  it("las descartadas se hidratan aparte y sólo con su bandeja abierta", () => {
    const { result } = montar();
    expect(estado.descartadasPedidas).toEqual({ ids: ["D"], enabled: false });

    act(() => result.current.setSegment("descartadas"));
    expect(estado.descartadasPedidas).toEqual({ ids: ["D"], enabled: true });
    expect(result.current.rows.map((r) => r.id_externo)).toEqual(["D"]);
  });

  it("«Próximas» no devuelve filas de ranking: las pinta su propia bandeja", () => {
    const { result } = montar();
    act(() => result.current.setSegment("proximas"));
    expect(result.current.rows).toEqual([]);
    expect(result.current.active).toBeUndefined();
  });

  it("descartar sella score y banda conocida; una banda desconocida viaja como null", () => {
    const { result } = montar();
    act(() => result.current.dismiss(tender("X", { score: 42, band: "Inventada" as RadarTender["band"] })));
    expect(dismissMutate).toHaveBeenCalledWith(
      { idExterno: "X", score: 42, banda: null, desglose: null },
      expect.objectContaining({ onSuccess: expect.any(Function) }),
    );
    // El aviso con «Deshacer» no aparece antes de confirmarse el POST.
    expect(toastCall).not.toHaveBeenCalled();

    // Con su desglose: es la mitad «no encaja» de la propuesta de pesos por triaje.
    act(() => result.current.dismiss(tender("Y", { score: 88, band: "Caliente", desglose: { afinidad: 30 } })));
    expect(dismissMutate).toHaveBeenLastCalledWith(
      {
        idExterno: "Y",
        score: 88,
        banda: "Caliente",
        desglose: { afinidad: 30 },
      },
      expect.objectContaining({ onSuccess: expect.any(Function) }),
    );
  });

  it("el triaje lleva si se abrió la explicación del score de esa señal (F1.3)", () => {
    const { result } = montar();
    act(() => result.current.marcarExplicacion(tender("LEIDA")));
    act(() => result.current.aplazar(tender("LEIDA", { score: 60, band: "Tibia" }), "silenciar", 30));
    expect(dismissMutate).toHaveBeenLastCalledWith(
      {
        idExterno: "LEIDA",
        score: 60,
        banda: "Tibia",
        desglose: null,
        explicacionAbierta: true,
        accion: "silenciar",
        dias: 30,
      },
      expect.objectContaining({ onSuccess: expect.any(Function) }),
    );
    // Otra señal sin explicación abierta no la hereda.
    act(() => result.current.dismiss(tender("OTRA", { score: 50, band: "Tibia" })));
    expect(dismissMutate).toHaveBeenLastCalledWith(
      { idExterno: "OTRA", score: 50, banda: "Tibia", desglose: null },
      expect.objectContaining({ onSuccess: expect.any(Function) }),
    );
  });

  it("el filtro por etiqueta deja sólo las señales cuyo favorito la lleva (F1.6)", () => {
    etiquetasPorObjeto.B = [{ id: 7, nombre: "Q4", color: "#2563eb" }];
    const { result } = montar();
    act(() => result.current.setSegment("todas"));
    expect(result.current.rows.map((t) => t.id_externo)).toEqual(["B", "C", "A"]);

    act(() => result.current.etiqueta.setFiltro("7"));
    expect(result.current.rows.map((t) => t.id_externo)).toEqual(["B"]);
    // Los contadores son del ranking, no del filtro de cliente: no se recalculan.
    expect(result.current.counts.todas).toBe(4);
    delete etiquetasPorObjeto.B;
  });

  it("«Siguiendo» cuenta y pinta las seguidas aunque no entren en el top-24", () => {
    estado.seguidas = ["C", "X", "Y"];
    estado.fueraDelRanking = [tender("X", { score: 40 }), tender("Y", { score: 95 })];
    const { result } = montar();
    expect(result.current.counts.siguiendo).toBe(3);

    act(() => result.current.setSegment("siguiendo"));
    expect(result.current.rows.map((r) => r.id_externo)).toEqual(["Y", "C", "X"]);
  });

  describe("restaurar todas las descartadas", () => {
    /** Opciones del aviso que sale al confirmar (`toast(titulo, opciones)`). */
    function aviso() {
      const opciones = toastCall.mock.calls.at(-1)?.[1] as {
        action: { onClick: () => void };
        onAutoClose: () => void;
        onDismiss: () => void;
      };
      return opciones;
    }

    it("el botón pide confirmación con el recuento y no escribe", () => {
      estado.descartadas = ["D", "A"];
      const { result } = montar();
      act(() => result.current.restoreAll());
      expect(result.current.confirmarRestaurar).toMatchObject({ abierto: true, total: 2 });
      expect(restoreMutate).not.toHaveBeenCalled();

      act(() => result.current.confirmarRestaurar.cancelar());
      expect(result.current.confirmarRestaurar.abierto).toBe(false);
      expect(restoreMutate).not.toHaveBeenCalled();
    });

    it("al confirmar salen del segmento y se escriben cuando el aviso se cierra", () => {
      estado.descartadas = ["D", "A"];
      const { result } = montar();
      act(() => result.current.restoreAll());
      act(() => result.current.confirmarRestaurar.confirmar());

      expect(restoreMutate).not.toHaveBeenCalled();
      expect(result.current.dismissedCount).toBe(0);
      expect(result.current.counts.descartadas).toBe(0);
      expect(toastCall.mock.calls.at(-1)?.[0]).toBe("2 descartadas vuelven a la bandeja");

      act(() => aviso().onAutoClose());
      expect(restoreMutate.mock.calls.map((c) => c[0])).toEqual(["D", "A"]);
      // Cerrar el aviso a mano después no vuelve a escribir.
      act(() => aviso().onDismiss());
      expect(restoreMutate).toHaveBeenCalledTimes(2);
    });

    it("«Deshacer» las devuelve sin escribir nada", () => {
      estado.descartadas = ["D", "A"];
      const { result } = montar();
      act(() => result.current.restoreAll());
      act(() => result.current.confirmarRestaurar.confirmar());

      act(() => aviso().action.onClick());
      // sonner cierra el aviso tras la acción: ese cierre tampoco escribe.
      act(() => aviso().onDismiss());
      expect(restoreMutate).not.toHaveBeenCalled();
      expect(result.current.dismissedCount).toBe(2);
    });
  });

  it("seguir y dejar de seguir alternan según el estado real de la watchlist", () => {
    const { result } = montar();
    act(() => result.current.toggleFollow(tender("C")));
    expect(removeWatchlist).toHaveBeenCalledWith("C");
    act(() => result.current.toggleFollow(tender("A")));
    expect(addWatchlist).toHaveBeenCalledWith("A");
  });

  it("abrir oportunidad cambia a su organización y navega; si falla, lo dice", async () => {
    createPursuit.mockResolvedValueOnce({ id: 12, organization_id: 4 });
    const { result } = montar();
    await act(() =>
      result.current.openPursuit(tender("B", { score: 90, band: "Caliente", desglose: { afinidad: 30, importe: 12 } })),
    );
    // El desglose también se sella: es lo que la propuesta de pesos compara.
    expect(createPursuit).toHaveBeenCalledWith({
      licitacion_id: "B",
      score_al_abrir: 90,
      banda_al_abrir: "Caliente",
      desglose_al_abrir: { afinidad: 30, importe: 12 },
    });
    expect(setActiveOrganizationId).toHaveBeenCalledWith(4);
    expect(push).toHaveBeenCalledWith("/oportunidades/12");

    createPursuit.mockRejectedValueOnce(new Error("Sin permisos en la organización"));
    await act(() => result.current.openPursuit(tender("A")));
    // Un título humano en el `meta` del hook, que el aviso global pinta con el
    // porqué de la API de descripción; la consola no añade otro toast (D6).
    expect(useCreatePursuitMock).toHaveBeenCalledWith({ errorTitle: "No se pudo abrir la oportunidad" });
    expect(toastError).not.toHaveBeenCalled();
  });

  it("lee la última visita al montar y la reescribe al salir", () => {
    setJSON("radar-last-visit", 1234);
    const { result, unmount } = montar();
    expect(result.current.lastVisit).toBe(1234);

    unmount();
    expect(getJSON<number>("radar-last-visit", 0)).toBeGreaterThan(1234);
  });
});
