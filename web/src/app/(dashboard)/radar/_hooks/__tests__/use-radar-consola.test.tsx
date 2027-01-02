import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { OnUrlUpdateFunction } from "nuqs/adapters/testing";
import type { RadarTender } from "@/hooks/use-radar";
import { getJSON, setJSON } from "@/lib/storage";
import { conAmbito } from "@/test/con-ambito";

/**
 * `useRadarConsola` sin árbol de render. `radar/__tests__/page.test.tsx` prueba
 * las acciones a través de la pantalla con `useFilters` doblado; aquí el ámbito
 * es el real (nuqs leyendo la URL). Los hooks de datos se doblan: su contrato
 * HTTP lo prueban `hooks/__tests__/use-radar.test.tsx` y el prefetch del Radar.
 */

const push = vi.fn();
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push }),
  useSearchParams: () => new URLSearchParams(),
}));

const { toast } = vi.hoisted(() => ({ toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn() }) }));
vi.mock("@/lib/toast", () => ({ toast }));

const estado = {
  items: [] as RadarTender[],
  // Las que ya son oportunidad: solo vienen en el ranking de «Todas».
  conOportunidad: [] as RadarTender[],
  total: 0,
  cargando: false,
  descartadas: [] as string[],
  seguidas: [] as string[],
  // Los que se están abriendo como oportunidad, desde la lista o desde la ficha.
  abiertos: [] as string[],
  // Seguidas que no entran en el top-24 del ranking: sólo llegan por `ids=`.
  fueraDelRanking: [] as RadarTender[],
  proximasTotal: 3 as number | null,
  tecnologiaPedida: undefined as string | null | undefined,
  // «Para ti» en cada ranking que se pide de verdad: el de la Bandeja y el de «Todas».
  paraTiPedido: new Map<"bandeja" | "todas", boolean>(),
  descartadasPedidas: undefined as { ids: string[]; enabled: boolean } | undefined,
};

const dismissMutate = vi.fn();
const restoreMutate = vi.fn();
vi.mock("@/hooks/use-radar", async (importOriginal) => {
  const porIds = (ids: string[], enabled: boolean) => ({
    items: enabled ? [...estado.items, ...estado.fueraDelRanking].filter((t) => ids.includes(t.id_externo)) : [],
    isLoading: false,
  });
  return {
    ...(await importOriginal<typeof import("@/hooks/use-radar")>()),
    useRadar: (
      tecnologia: string | null,
      _soloElegibles: boolean,
      _deMisAlertas: boolean,
      { conOportunidad = false, paraTi = false, enabled = true } = {},
    ) => {
      estado.tecnologiaPedida = tecnologia;
      if (enabled) estado.paraTiPedido.set(conOportunidad ? "todas" : "bandeja", paraTi);
      const items = conOportunidad ? [...estado.items, ...estado.conOportunidad] : estado.items;
      const total = Math.max(items.length, estado.total);
      const cargado = enabled && !estado.cargando;
      return {
        data: cargado ? { items, total, signals: null } : undefined,
        isLoading: !cargado,
        error: null,
        refetch: vi.fn(),
      };
    },
    useRadarDismissals: () => ({ data: estado.descartadas }),
    useRadarDismissedTenders: (ids: string[], enabled: boolean) => {
      estado.descartadasPedidas = { ids, enabled };
      return porIds(ids, enabled);
    },
    useRadarFollowedTenders: porIds,
    useDismissRadarTender: () => ({ mutate: dismissMutate }),
    useRestoreRadarTender: () => ({ mutate: restoreMutate }),
  };
});

const addWatchlist = vi.fn();
const removeWatchlist = vi.fn();
vi.mock("@/hooks/use-watchlist-items", () => ({
  useWatchlistItems: () => ({ data: estado.seguidas.map((id_externo) => ({ id_externo })) }),
  useAddWatchlistItem: () => ({ mutate: addWatchlist }),
  useRemoveWatchlistItem: () => ({ mutate: removeWatchlist }),
}));

const createPursuit = vi.fn();
const useCreatePursuitMock = vi.fn((_meta?: unknown) => ({ mutateAsync: createPursuit, isPending: false }));
vi.mock("@/hooks/use-pursuits", () => ({
  useCreatePursuit: (meta?: unknown) => useCreatePursuitMock(meta),
  useExpedientesAbiertos: () => estado.abiertos,
}));

const setActiveOrganizationId = vi.fn();
vi.mock("@/hooks/use-organization", () => ({
  useOrganizationStore: (selector: (s: unknown) => unknown) => selector({ setActiveOrganizationId }),
  useActiveOrganizationId: () => null,
  organizacionResuelta: () => true,
}));

const etiquetasPorObjeto: Record<string, { id: number; nombre: string; color: string }[]> = {};
vi.mock("@/hooks/use-etiquetas", () => ({
  useEtiquetas: () => ({ data: [] }),
  useEtiquetasDe: (_tipo: string, ids: readonly string[]) => ({
    data: ids.length > 0 ? etiquetasPorObjeto : undefined,
    isLoading: false,
  }),
}));

vi.mock("../use-radar-proximas", () => ({
  useRadarProximas: () => ({ items: [], total: estado.proximasTotal }),
}));
vi.mock("../use-radar-subcontratas", () => ({
  useRadarSubcontratas: (abierta: boolean) => ({ data: abierta ? { items: [], total: 12 } : undefined }),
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

function montar(searchParams = "") {
  const { result, unmount } = renderHook(() => useRadarConsola(), { wrapper: conAmbito(searchParams) });
  return { result, unmount, filas: () => result.current.rows.map((r) => r.id_externo) };
}

const enDias = (n: number) => new Date(Date.now() + n * 86_400_000).toISOString();

beforeEach(() => {
  estado.items = [
    tender("A", { score: 60, importe: 10, fecha_limite: enDias(20) }),
    tender("B", { score: 90, importe: 30, fecha_limite: null }),
    tender("C", { score: 75, importe: 20, fecha_limite: enDias(2) }),
    tender("D", { score: 10, importe: 99 }),
  ];
  estado.descartadas = ["D"];
  estado.seguidas = ["C"];
  estado.abiertos = [];
  estado.fueraDelRanking = [];
  estado.conOportunidad = [];
  estado.total = 0;
  estado.cargando = false;
  estado.proximasTotal = 3;
  localStorage.clear();
});

describe("useRadarConsola", () => {
  it.each([
    ["?tecnologia=SAP,Oracle&ccaa=MD", "SAP"],
    ["?ccaa=MD", null],
  ])("con el ámbito %s el ranking se pide para %s", (ambito, tecnologia) => {
    montar(ambito);
    expect(estado.tecnologiaPedida).toBe(tecnologia);
  });

  it("cuenta cada bandeja: la bandeja excluye descartadas y seguidas", () => {
    const { result, filas } = montar();
    expect(result.current.counts).toEqual({
      bandeja: 2,
      proximas: 3,
      subcontratas: null,
      siguiendo: 1,
      descartadas: 1,
      todas: null,
    });
    expect(filas()).toEqual(["B", "A"]);
  });

  it("CU-10: «Todas» suma lo que ya es oportunidad, y su contador sigue sabiéndose al volver", () => {
    estado.conOportunidad = [tender("E", { score: 99, pursuit_id: 7, pursuit_status: "preparing" })];
    const { result, filas } = montar();
    act(() => result.current.setSegment("todas"));
    expect(filas()).toEqual(["E", "B", "C", "A"]);
    expect(result.current.counts).toMatchObject({ bandeja: 2, todas: 5 });

    act(() => result.current.setSegment("bandeja"));
    expect(filas()).toEqual(["B", "A"]);
    expect(result.current.counts.todas).toBe(5);
  });

  it("con la bandeja recortada, «Todas» tiene como mínimo las mismas: 4+", () => {
    estado.total = 90;
    const { result } = montar();
    expect(result.current.counts).toMatchObject({ bandeja: 2, todas: 4 });
    expect(result.current.recortadas).toEqual({ bandeja: true, todas: true });
  });

  it("«De mis alertas» no trae las que son oportunidad: «Todas» es la misma lista", () => {
    estado.conOportunidad = [tender("E")];
    const { result, filas } = montar("?bandeja=todas&alertas=1");
    expect(filas()).toEqual(["B", "C", "A"]);
    expect(result.current.counts.todas).toBe(4);
  });

  it("mientras el ranking carga no afirma un cero", () => {
    estado.cargando = true;
    expect(montar().result.current.counts).toMatchObject({ bandeja: null, todas: null });
  });

  it("ordena por plazo (sin plazo al final) y por importe", () => {
    const { result, filas } = montar();
    act(() => result.current.setSegment("todas"));
    expect(filas()).toEqual(["B", "C", "A"]);

    act(() => result.current.setSort("plazo"));
    expect(filas()).toEqual(["C", "A", "B"]);

    act(() => result.current.setSort("importe"));
    expect(filas()).toEqual(["B", "C", "A"]);
  });

  it("cambiar de bandeja vuelve a la primera fila, y el índice activo nunca se sale", () => {
    const { result, filas } = montar();
    act(() => result.current.setSelected(1));
    expect(result.current.active?.id_externo).toBe("A");

    act(() => result.current.setSegment("siguiendo"));
    expect(result.current.activeIndex).toBe(0);
    expect(filas()).toEqual(["C"]);

    act(() => result.current.setSelected(7));
    expect(result.current.activeIndex).toBe(0);
    expect(result.current.active?.id_externo).toBe("C");
  });

  describe("al volver de otra pantalla", () => {
    /** Monta con historial: `url()` es la query que quedaría al irse. */
    function montarConUrl(search = "") {
      const onUrlUpdate = vi.fn<OnUrlUpdateFunction>();
      const vista = renderHook(() => useRadarConsola(), {
        wrapper: conAmbito(search, undefined, { onUrlUpdate, hasMemory: true }),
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

    it("si salió porque se abrió su oportunidad no: escribir la URL cancelaría la navegación a ella", async () => {
      const { result, rerender, url } = montarConUrl("?fila=A");
      // Da igual quién la abra, la lista o la ficha de al lado: el ranking la deja fuera antes de llegar.
      estado.abiertos = ["A"];
      estado.items = estado.items.filter((item) => item.id_externo !== "A");
      rerender();
      await new Promise((resolver) => setTimeout(resolver, 100));
      expect(url()).toBe("?fila=A");
      expect(result.current.active).toBeDefined();
    });

    it("sin tocar nada, la URL se queda limpia", async () => {
      const { url } = montarConUrl();
      await new Promise((resolver) => setTimeout(resolver, 100));
      expect(url()).toBe("");
    });
  });

  it("CU-17: «Para ti» recorta las dos bandejas del ranking, y «Todas» sigue trayendo lo que ya es oportunidad", () => {
    estado.paraTiPedido.clear();
    estado.conOportunidad = [tender("ABIERTA")];
    const { result, filas } = montar("?para_ti=1");
    expect(Object.fromEntries(estado.paraTiPedido)).toEqual({ bandeja: true });

    act(() => result.current.setSegment("todas"));
    expect(Object.fromEntries(estado.paraTiPedido)).toEqual({ bandeja: true, todas: true });
    expect(filas()).toContain("ABIERTA");
  });

  it("las descartadas se hidratan aparte y sólo con su bandeja abierta", () => {
    const { result, filas } = montar();
    expect(estado.descartadasPedidas).toEqual({ ids: ["D"], enabled: false });

    act(() => result.current.setSegment("descartadas"));
    expect(estado.descartadasPedidas).toEqual({ ids: ["D"], enabled: true });
    expect(filas()).toEqual(["D"]);
  });

  it("«Próximas» sin dato dice null, no cero, y no devuelve filas de ranking", () => {
    estado.proximasTotal = null;
    const { result, filas } = montar();
    expect(result.current.counts.proximas).toBeNull();

    act(() => result.current.setSegment("proximas"));
    expect(filas()).toEqual([]);
    expect(result.current.active).toBeUndefined();
  });

  it("«Subcontratas» se pide al abrirla y tampoco devuelve filas de ranking", () => {
    const { result, filas } = montar();
    expect(result.current.subcontratas.data).toBeUndefined();

    act(() => result.current.setSegment("subcontratas"));
    expect(result.current.counts.subcontratas).toBe(12);
    expect(filas()).toEqual([]);
    expect(result.current.active).toBeUndefined();
  });

  it("«Siguiendo» cuenta y pinta las seguidas aunque no entren en el top-24", () => {
    estado.seguidas = ["C", "X", "Y"];
    estado.fueraDelRanking = [tender("X", { score: 40 }), tender("Y", { score: 95 })];
    const { result, filas } = montar();
    expect(result.current.counts.siguiendo).toBe(3);

    act(() => result.current.setSegment("siguiendo"));
    expect(filas()).toEqual(["Y", "C", "X"]);
  });

  it("el filtro por etiqueta deja sólo las señales cuyo favorito la lleva (F1.6)", () => {
    etiquetasPorObjeto.B = [{ id: 7, nombre: "Q4", color: "#2563eb" }];
    const { result, filas } = montar();
    act(() => result.current.setSegment("todas"));
    expect(filas()).toEqual(["B", "C", "A"]);

    act(() => result.current.etiqueta.setFiltro("7"));
    expect(filas()).toEqual(["B"]);
    // Los contadores son del ranking, no del filtro de cliente: no se recalculan.
    expect(result.current.counts.todas).toBe(4);
    delete etiquetasPorObjeto.B;
  });

  describe("el triaje sella lo que se vio al decidir", () => {
    const conExito = expect.objectContaining({ onSuccess: expect.any(Function) });

    it("score, desglose y banda conocida; una banda desconocida viaja como null", () => {
      const { result } = montar();
      act(() => result.current.dismiss(tender("X", { score: 42, band: "Inventada" as RadarTender["band"] })));
      expect(dismissMutate).toHaveBeenCalledWith({ idExterno: "X", score: 42, banda: null, desglose: null }, conExito);
      // El aviso con «Deshacer» no aparece antes de confirmarse el POST.
      expect(toast).not.toHaveBeenCalled();

      act(() => result.current.dismiss(tender("Y", { score: 88, band: "Caliente", desglose: { afinidad: 30 } })));
      expect(dismissMutate).toHaveBeenLastCalledWith(
        { idExterno: "Y", score: 88, banda: "Caliente", desglose: { afinidad: 30 } },
        conExito,
      );
    });

    it("si se abrió la explicación del score de esa señal, y no de otra (F1.3)", () => {
      const { result } = montar();
      const sello = { score: 50, banda: "Tibia", desglose: null };
      act(() => result.current.marcarExplicacion(tender("LEIDA")));
      act(() => result.current.aplazar(tender("LEIDA"), "silenciar", 30));
      expect(dismissMutate).toHaveBeenLastCalledWith(
        { ...sello, idExterno: "LEIDA", explicacionAbierta: true, accion: "silenciar", dias: 30 },
        conExito,
      );
      act(() => result.current.dismiss(tender("OTRA")));
      expect(dismissMutate).toHaveBeenLastCalledWith({ ...sello, idExterno: "OTRA" }, conExito);
    });
  });

  describe("restaurar todas las descartadas", () => {
    function pedir() {
      estado.descartadas = ["D", "A"];
      const { result } = montar();
      act(() => result.current.restoreAll());
      return result;
    }
    /** Opciones del aviso que sale al confirmar (`toast(titulo, opciones)`). */
    const aviso = () => toast.mock.calls.at(-1)![1];

    it("el botón pide confirmación con el recuento y no escribe", () => {
      const result = pedir();
      expect(result.current.confirmarRestaurar).toMatchObject({ abierto: true, total: 2 });

      act(() => result.current.confirmarRestaurar.cancelar());
      expect(result.current.confirmarRestaurar.abierto).toBe(false);
      expect(restoreMutate).not.toHaveBeenCalled();
    });

    it("al confirmar salen del segmento y se escriben cuando el aviso se cierra", () => {
      const result = pedir();
      act(() => result.current.confirmarRestaurar.confirmar());

      expect(restoreMutate).not.toHaveBeenCalled();
      expect(result.current.dismissedCount).toBe(0);
      expect(result.current.counts.descartadas).toBe(0);
      expect(toast.mock.calls.at(-1)![0]).toBe("2 descartadas vuelven a la bandeja");

      act(() => aviso().onAutoClose());
      expect(restoreMutate.mock.calls.map((c) => c[0])).toEqual(["D", "A"]);
      // Cerrar el aviso a mano después no vuelve a escribir.
      act(() => aviso().onDismiss());
      expect(restoreMutate).toHaveBeenCalledTimes(2);
    });

    it("«Deshacer» las devuelve sin escribir nada", () => {
      const result = pedir();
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

  it("abrir oportunidad cambia a su organización y navega", async () => {
    createPursuit.mockResolvedValueOnce({ id: 12, organization_id: 4 });
    const { result } = montar();
    const desglose = { afinidad: 30, importe: 12 };
    await act(() => result.current.openPursuit(tender("B", { score: 90, band: "Caliente", desglose })));
    // El desglose también se sella: es lo que la propuesta de pesos compara.
    expect(createPursuit).toHaveBeenCalledWith({
      licitacion_id: "B",
      score_al_abrir: 90,
      banda_al_abrir: "Caliente",
      desglose_al_abrir: desglose,
    });
    expect(setActiveOrganizationId).toHaveBeenCalledWith(4);
    expect(push).toHaveBeenCalledWith("/oportunidades/12");
  });

  it("si abrir falla no navega, y el aviso es solo el global, con el título del hook", async () => {
    createPursuit.mockRejectedValueOnce(new Error("Sin permisos en la organización"));
    const { result } = montar();
    await act(() => result.current.openPursuit(tender("A")));

    expect(createPursuit).toHaveBeenCalled();
    expect(useCreatePursuitMock).toHaveBeenCalledWith({ errorTitle: "No se pudo abrir la oportunidad" });
    expect(toast.error).not.toHaveBeenCalled();
    expect(push).not.toHaveBeenCalled();
  });

  it("lee la última visita al montar y la reescribe al salir", () => {
    setJSON("radar-last-visit", 1234);
    const { result, unmount } = montar();
    expect(result.current.lastVisit).toBe(1234);

    unmount();
    expect(getJSON<number>("radar-last-visit", 0)).toBeGreaterThan(1234);
  });
});
