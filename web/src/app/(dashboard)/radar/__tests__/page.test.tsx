import * as React from "react";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, act, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { NuqsTestingAdapter, type OnUrlUpdateFunction } from "nuqs/adapters/testing";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { RadarTender, ScoringSignals } from "@/hooks/use-radar";
import { fetchWithAuth } from "@/lib/api-client";
import { diaISOEnDias } from "@/lib/utils";
import { accionRadar, RadarDecision } from "../_components/radar-decision";

/**
 * El Radar es ahora una consola tabular con inspector en el mismo plano, pero
 * las capacidades que fija este suite son las mismas de antes: la banda que
 * puntuó el backend, el alcance declarado de la lista, seguir / dejar de
 * seguir, descartar con deshacer (y restaurar en bloque), abrir oportunidad y
 * el fallo de carga como alerta.
 */

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

const toastSuccess = vi.fn();
const toastError = vi.fn();
const toastCall = vi.fn();
vi.mock("@/lib/toast", () => {
  const toast = (...a: unknown[]) => toastCall(...a);
  toast.success = (...a: unknown[]) => toastSuccess(...a);
  toast.error = (...a: unknown[]) => toastError(...a);
  return { toast };
});

const createPursuit = vi.fn().mockResolvedValue({ id: 7, organization_id: 3 });
// El aviso de error es el global de mutaciones con el `meta` que recibe el
// hook (D6): el test comprueba el título que se le pasa, no un toast propio.
const useCreatePursuitMock = vi.fn((_meta?: unknown) => ({ mutateAsync: createPursuit, isPending: false }));
// La franja de calidad del Radar (S3.2) lee `radar_quality` de
// `GET /pursuits/metrics`. Sin métrica no se pinta, que es el caso por defecto
// de casi todos los tests de este fichero.
const metricsState: { data?: { radar_quality?: unknown } } = { data: undefined };
vi.mock("@/hooks/use-pursuits", () => ({
  useCreatePursuit: (meta?: unknown) => useCreatePursuitMock(meta),
  usePursuitMetrics: () => metricsState,
  usePipelineAgenda: () => ({
    data: {
      items: [
        {
          kind: "pursuit",
          due_kind: "plazo",
          dias_restantes: 8,
          licitacion_id: "LIC-1",
          pursuit_id: 1,
          titulo: "La misma",
        },
        {
          kind: "pursuit",
          due_kind: "plazo",
          dias_restantes: 8,
          licitacion_id: "OTRA",
          pursuit_id: 2,
          titulo: "Otra oferta",
        },
        {
          kind: "pursuit",
          due_kind: "accion",
          dias_restantes: 8,
          licitacion_id: "ACC",
          pursuit_id: 3,
          titulo: "Una tarea",
        },
      ],
    },
  }),
}));

const addWatchlist = vi.fn();
const removeWatchlist = vi.fn();
const watchedItems: Array<{ id_externo: string }> = [];
vi.mock("@/hooks/use-watchlist-items", () => ({
  useAddWatchlistItem: () => ({ mutate: addWatchlist, mutateAsync: addWatchlist, isPending: false }),
  useRemoveWatchlistItem: () => ({
    mutate: removeWatchlist,
    mutateAsync: removeWatchlist,
    isPending: false,
  }),
  useWatchlistItems: () => ({ data: watchedItems }),
}));

const setActiveOrganizationId = vi.fn();
vi.mock("@/hooks/use-organization", () => ({
  useOrganizationStore: (selector: (s: unknown) => unknown) => selector({ setActiveOrganizationId }),
  // La competencia esperada del inspector pregunta con la organización activa.
  useActiveOrganizationId: () => null,
  organizacionResuelta: (id: number | null | undefined) => id !== undefined,
}));
// `useSeguimiento` instancia también la fuente de cuentas (deshabilitada para
// una licitación), que lee la organización activa: en blanco, como el resto de
// fuentes que el Radar no usa.
vi.mock("@/hooks/use-seguir-cuenta", () => ({
  useCuentaDeOrgano: () => ({ data: undefined, isPending: false }),
  useSeguirCuenta: () => ({ mutate: vi.fn(), isPending: false }),
  useDejarDeSeguirOrgano: () => ({ mutate: vi.fn(), isPending: false }),
}));
// F1.6 — sin etiquetas en la organización el filtro no se pinta ni filtra.
vi.mock("@/hooks/use-etiquetas", () => ({
  useEtiquetas: () => ({ data: [] }),
  useEtiquetasDe: () => ({ data: {}, isLoading: false }),
}));

const refetch = vi.fn();
const radarState: {
  data?: { items: RadarTender[]; signals?: ScoringSignals | null; total?: number; reglasActivas?: number | null };
  isLoading: boolean;
  error: unknown;
  refetch: typeof refetch;
} = { data: undefined, isLoading: false, error: null, refetch };

const SIGNALS_SANAS: ScoringSignals = {
  competencia: "ok",
  margen: "ok",
  // `margen` dice si la señal funciona; `margen_origen` dice de qué está hecha.
  // `predicciones_baja` guarda en las mismas columnas el p50 de un modelo
  // entrenado y el del baseline histórico, y hasta 2026-09 el consumidor no
  // podía separarlos: un score sostenido por la media histórica se presentaba
  // igual que uno sostenido por un modelo. Aquí el caso sano es "modelo".
  margen_origen: "modelo",
  percentiles_fuente: "universo_vivo",
  afinidad_metodo: "keyword_cpv_fallback",
  // `afinidad_metodo` dice **cómo** se calculó la afinidad; `afinidad_origen`,
  // **con qué portfolio** (S2.4): el perfil personal si lo hay, y si no el de
  // la organización. El caso sano es el perfil propio. Lleva `default` en el
  // esquema, así que el servidor siempre lo manda y el tipo generado lo exige.
  afinidad_origen: "perfil",
  perfil: "ok",
  senal_tecnica: "ok",
  // F1.4: la penalización por órgano que anula a menudo, operativa.
  anulacion_organo: "ok",
};

// El triaje es server-side: la página lee los descartes y muta contra
// `/api/v1/radar/dismissals`. El stub replica esa ida y vuelta con un store
// suscribible — mutar un array suelto no provocaría el re-render que sí
// provoca la invalidación de react-query en producción.
let dismissedIds: string[] = [];
let decisiones: { ids: string[]; puede_decidir_equipo: boolean; historial: object[] } | undefined;
const dismissalListeners = new Set<() => void>();
function setDismissed(next: string[]) {
  dismissedIds = next;
  dismissalListeners.forEach((listener) => listener());
}
function useDismissedStub() {
  const [, force] = React.useReducer((n: number) => n + 1, 0);
  React.useEffect(() => {
    dismissalListeners.add(force);
    return () => {
      dismissalListeners.delete(force);
    };
  }, []);
  return dismissedIds;
}
const dismissMutate = vi.fn(({ idExterno }: { idExterno: string }, opciones?: { onSuccess?: () => void }) => {
  setDismissed([...dismissedIds, idExterno]);
  opciones?.onSuccess?.();
});
const restoreMutate = vi.fn((id: string) => setDismissed(dismissedIds.filter((current) => current !== id)));
// El segmento "Descartadas" ya no sale del top-24 (el backend lo excluye): se
// hidrata por ids con el modo page-aligned. El stub las busca en el mismo
// conjunto sintético para que el segmento siga siendo navegable en el test.
function useDismissedTendersStub(ids: string[], enabled: boolean) {
  const items = enabled ? (radarState.data?.items ?? []).filter((t) => ids.includes(t.id_externo)) : [];
  return { items, isLoading: false };
}

vi.mock("@/hooks/use-radar", () => ({
  useRadar: () => radarState,
  useRadarDismissals: () => ({ data: useDismissedStub(), decisiones }),
  useRadarDismissedTenders: (ids: string[], enabled: boolean) => useDismissedTendersStub(ids, enabled),
  // «Siguiendo» también se hidrata por ids: mismo stub, mismo conjunto sintético.
  useRadarFollowedTenders: (ids: string[], enabled: boolean) => useDismissedTendersStub(ids, enabled),
  useDismissRadarTender: () => ({ mutate: dismissMutate }),
  useRestoreRadarTender: () => ({ mutate: restoreMutate }),
  // `esBandaConocida` es una función pura, no un hook: se deja la de verdad.
  // Stubearla con `vi.fn()` haría pasar el test con cualquier etiqueta, que es
  // justo lo que la función existe para impedir.
  esBandaConocida: (valor: unknown): boolean =>
    typeof valor === "string" && ["Caliente", "Atractiva", "Tibia", "Descarte"].includes(valor),
}));

// El inspector consulta la competencia esperada del expediente; en jsdom no hay
// backend, así que se devuelve una sin datos y el bloque enseña sus motivos.
// El resto de llamadas reciben `{}`. El resto del módulo (ApiError, los
// mensajes por estado) es el real: los errores se cuentan con
// `getErrorMessage`, que los necesita.
const COMPETENCIA_SIN_DATOS = {
  licitacion_id: "ES-1",
  ofertas: { ventana_meses: 24, sin_datos: "Ningún expediente comparable publica sus ofertas." },
  rivales: { ventana_meses: 36, items: [], sin_datos: "Ninguna adjudicación en el segmento." },
  calculado_en: "2026-10-01T00:00:00+00:00",
};
vi.mock("@/lib/api-client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api-client")>()),
  fetchWithAuth: vi.fn(async (url: string) => {
    if (url.includes("/competencia-esperada")) return COMPETENCIA_SIN_DATOS;
    if (url.includes("/checklist")) {
      return {
        requisitos_extraidos: 2,
        no_cumple: 1,
        desconocido_extraidos: 1,
        familias: [
          {
            familia: "certificaciones",
            etiqueta: "Certificaciones",
            veredicto: "no_cumple",
            items: [{ veredicto: "no_cumple", motivo: "ISO caducada" }],
          },
          {
            familia: "solvencia",
            etiqueta: "Solvencia",
            veredicto: "desconocido",
            items: [{ veredicto: "desconocido" }],
          },
        ],
      };
    }
    return {};
  }),
}));

// RadarPage lee `filters.tecnologias` vía el hook nuqs-backed `useFilters`;
// se stubea igual que en saved-views-menu.test.tsx para no requerir un
// NuqsAdapter real en jsdom.
const filtersStub = {
  q: "",
  rango: { desde: null, hasta: null },
  estados: [] as string[],
  ccaas: [] as string[],
  tecnologias: [] as string[],
  importeMin: null,
  setQ: vi.fn(),
  setRango: vi.fn(),
  setEstados: vi.fn(),
  setCcaas: vi.fn(),
  setTecnologias: vi.fn(),
  setImporteMin: vi.fn(),
  resetFilters: vi.fn(),
};
vi.mock("@/lib/filters", () => ({
  useFilters: () => filtersStub,
  useWithFilters: () => (path: string) => `${path}?ambito`,
}));

// La pantalla es `RadarView`; `page.tsx` solo la envuelve en servidor con el
// prefetch, que en jsdom no tiene cabeceras de petición que leer.
import { RadarView as RadarPage } from "@/app/(dashboard)/radar/_components/radar-view";

let client: QueryClient;

/** `ver` es la ficha flotante que la URL trae abierta; `alertas`, el filtro «De mis alertas». */
function renderRadar(ver?: string, alertas?: string) {
  client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(arbol(ver, alertas));
}

function arbol(ver?: string, alertas?: string) {
  // Las acciones de fila (seguir / descartar / abrir) llevan `Tooltip`, y
  // `Tooltip.Root` de Radix revienta sin un `TooltipProvider` por encima: en la
  // app lo pone `components/providers.tsx`, aquí hay que ponerlo a mano.
  return (
    <NuqsTestingAdapter
      searchParams={{ ...(ver && { ver }), ...(alertas && { alertas }) }}
      onUrlUpdate={onUrlUpdate}
      hasMemory
    >
      <QueryClientProvider client={client}>
        <TooltipProvider>
          <RadarPage />
        </TooltipProvider>
      </QueryClientProvider>
    </NuqsTestingAdapter>
  );
}

const onUrlUpdate = vi.fn<OnUrlUpdateFunction>();

/** La ficha que `abrirFicha` dejó en la URL. */
const fichaEnUrl = () => new URLSearchParams(window.location.search).get("ver");

function tender(overrides: Partial<RadarTender> = {}): RadarTender {
  return {
    id_externo: "LIC-1",
    titulo: "Mantenimiento SAP",
    // `score` y `band` son obligatorios en `ScoredOpportunity`: el `as` de
    // abajo los ocultaba, y desde que el descarte los sella (v93) la ausencia
    // se notaba en las aserciones. El fixture dice ahora lo que dice la API.
    score: 87,
    band: "Caliente",
    organo_contratacion: "Ayuntamiento de Madrid",
    importe: 250000,
    estado: "PUB",
    fecha_publicacion: "2026-07-01T00:00:00Z",
    fecha_limite: null,
    ccaa: "MAD",
    cpv: "72000000",
    url: null,
    tecnologia: "SAP",
    ...overrides,
  } as RadarTender;
}

beforeEach(() => {
  setDismissed([]);
  decisiones = undefined;
  radarState.data = { items: [tender()], signals: SIGNALS_SANAS };
  radarState.isLoading = false;
  radarState.error = null;
  watchedItems.length = 0;
  metricsState.data = undefined;
  window.history.replaceState(null, "", "/radar");
});

afterEach(() => {
  vi.clearAllMocks();
});

describe("RadarPage", () => {
  it("retira el contraste al llegar la hora de cierre, pero no supone una hora si falta", () => {
    vi.useFakeTimers();
    try {
      vi.setSystemTime(new Date("2026-07-14T23:29:59Z"));
      const oferta = tender({ fecha_limite: "2026-07-14T23:30:00Z" });
      const { rerender } = render(<RadarDecision tender={oferta} />);
      expect(screen.getByText(/01:30 \(hora peninsular\)/)).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Contrastar capacidad y agenda" })).toBeInTheDocument();
      act(() => vi.advanceTimersByTime(1000));
      expect(screen.getByText(/Comprobar prórrogas/)).toBeInTheDocument();
      expect(screen.queryByRole("button")).toBeNull();
      expect(accionRadar(oferta, 0).accion).toBe("Comprobar prórrogas");
      rerender(<RadarDecision tender={tender({ fecha_limite: "2026-07-15" })} />);
      expect(screen.getByText(/Confirmar la hora de cierre/)).toBeInTheDocument();
      expect(screen.getByRole("button")).toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });

  it("explica la prioridad sin tomar un score alto por un requisito cumplido", () => {
    const alta = tender({ risk_flags: ["fuera_de_rango"] });
    expect(accionRadar(alta, 0).accion).toBe("Confirmar la hora de cierre");
    expect(accionRadar(alta, 12).motivo).toContain("fuera del rango");
    expect(accionRadar(tender({ estado: "ADJ" }), 2).accion).toBe("Consultar el resultado");
    expect(accionRadar(tender(), null).accion).toBe("Confirmar el plazo");
    expect(accionRadar(tender(), 4).accion).toBe("Revisar disponibilidad");
  });

  it("shows the band the backend scored, not a generic placeholder", () => {
    radarState.data = { items: [tender({ score: 87, band: "Caliente" })] };

    renderRadar();

    expect(screen.getAllByText("Caliente").length).toBeGreaterThan(0);
  });

  it("shows the score even when the band is not informative", () => {
    // `band` dejó de ser nullable al pasar el Radar a consumir
    // `ScoredOpportunity`: el scoring siempre la calcula. Lo que sí puede
    // llegar es una banda vacía, y el score tiene que verse igual.
    radarState.data = { items: [tender({ score: 61, band: "" })] };

    renderRadar();

    expect(screen.getAllByText("61").length).toBeGreaterThan(0);
    // Puntuada sin banda legible no es «sin puntuar»: ni la fila ni el
    // inspector se inventan una banda.
    expect(screen.queryByText("Sin puntuar")).not.toBeInTheDocument();
  });

  it("only says 'Sin puntuar' when the tender really has no score", () => {
    // La ausencia de score se declara aquí y no se hereda del fixture: desde que
    // éste trae `score`/`band` como los trae la API, apoyarse en que faltaran
    // habría hecho pasar este test por el motivo equivocado.
    radarState.data = { items: [tender({ score: undefined, band: undefined })] };
    renderRadar();

    // Lo dicen la fila (bajo la raya del score) y el chip del inspector, los
    // dos en frase: ya no hay un rótulo en versal que distinga uno de otro.
    expect(screen.getAllByText("Sin puntuar").length).toBeGreaterThan(0);
  });

  it("«Orden» reordena la bandeja por el criterio elegido", () => {
    radarState.data = {
      items: [
        tender({ id_externo: "LIC-1", titulo: "Mejor puntuada", score: 90, importe: 1000 }),
        tender({ id_externo: "LIC-2", titulo: "Más cara", score: 40, importe: 900000 }),
      ],
      signals: SIGNALS_SANAS,
    };
    renderRadar();
    const titulos = () =>
      screen.getAllByRole("button", { name: /^Ver ficha de / }).map((fila) => fila.getAttribute("aria-label"));
    expect(titulos()).toEqual(["Ver ficha de Mejor puntuada", "Ver ficha de Más cara"]);

    fireEvent.change(screen.getByRole("combobox", { name: "Orden" }), {
      target: { value: "importe" },
    });

    expect(titulos()).toEqual(["Ver ficha de Más cara", "Ver ficha de Mejor puntuada"]);
  });

  it("declara que la lista es el ranking de mercado, que es lo que ahora entrega", () => {
    radarState.data = { items: [tender()], signals: SIGNALS_SANAS, total: 765 };
    renderRadar();

    expect(screen.getByText("Las 1 mejores de 765")).toBeInTheDocument();
    // El recuento de la pestaña es lo cargado: el «+» dice que hay más detrás.
    expect(screen.getByRole("button", { name: "Bandeja 1+" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Todas 1+" })).toBeInTheDocument();
    // Y dónde están las demás, con el mismo ámbito.
    expect(screen.getByRole("link", { name: "Todas en Licitaciones" })).toHaveAttribute("href", "/detalle?ambito");

    // «Siguiendo» se carga por id: su lista no es el principio de ningún ranking.
    fireEvent.click(screen.getByRole("button", { name: /^Siguiendo/ }));
    expect(screen.queryByText(/mejores de/)).not.toBeInTheDocument();
  });

  it("si el ranking cabe entero, lo dice y cuenta sin «+»", () => {
    radarState.data = { items: [tender()], signals: SIGNALS_SANAS, total: 1 };
    renderRadar();

    expect(screen.getByText("El ranking entero, sin las descartadas")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Bandeja 1" })).toBeInTheDocument();
  });

  it("si ya sigues todas las que llegaron recortadas, no dice que la bandeja esté al día", () => {
    watchedItems.push({ id_externo: "LIC-1" });
    radarState.data = { items: [tender()], signals: SIGNALS_SANAS, total: 765 };
    const { unmount } = renderRadar(undefined, "1");
    expect(screen.getByText("Quedan más de tus alertas, con menos puntuación.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Ver todo el Radar" })).toBeInTheDocument();
    unmount();

    renderRadar();
    expect(screen.getByText("Ya has revisado las 1 mejores")).toBeInTheDocument();
    expect(screen.queryByText("Bandeja al día")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Bandeja 0" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Ver todas en Licitaciones" })).toHaveAttribute("href", "/detalle?ambito");
  });

  it("«De mis alertas» se pone y se quita desde la barra, y queda en la URL", async () => {
    renderRadar();

    fireEvent.click(screen.getByRole("button", { name: "De mis alertas" }));

    expect(screen.getByRole("button", { name: "De mis alertas" })).toHaveAttribute("aria-pressed", "true");
    await waitFor(() => expect(onUrlUpdate).toHaveBeenCalled());
    expect(onUrlUpdate.mock.calls.at(-1)![0].searchParams.get("alertas")).toBe("1");
    expect(screen.queryByText("El ranking entero, sin las descartadas")).not.toBeInTheDocument();
  });

  it("con «De mis alertas» dice cuántas quedan fuera del corte", () => {
    const dos = [tender(), tender({ id_externo: "LIC-2", titulo: "Soporte SAP" })];
    radarState.data = { items: dos, signals: SIGNALS_SANAS, total: 130, reglasActivas: 2 };
    renderRadar(undefined, "1");

    expect(screen.getByText(/Las 2 mejores de 130/)).toBeInTheDocument();
  });

  it("vacío con «De mis alertas»: distingue no tener reglas de haberlo revisado todo", () => {
    radarState.data = { items: [], signals: SIGNALS_SANAS, total: 0, reglasActivas: 0 };
    const { unmount } = renderRadar(undefined, "1");
    expect(screen.getByText("No tienes ninguna regla activa")).toBeInTheDocument();
    unmount();

    radarState.data = { items: [], signals: SIGNALS_SANAS, total: 0, reglasActivas: 2 };
    renderRadar(undefined, "1");
    expect(screen.getByText("Nada por revisar de tus alertas")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Ver todo el Radar" }));
    expect(screen.getByText("Bandeja al día")).toBeInTheDocument();
  });

  it("renders the countdown to the deadline the API now returns", () => {
    const inTenDays = new Date(Date.now() + 10 * 86_400_000).toISOString();
    radarState.data = { items: [tender({ fecha_limite: inTenDays })] };

    renderRadar();

    expect(screen.getByText("10 d")).toHaveClass("text-muted-foreground");
  });

  it("tiñe el plazo con los cortes de la ficha: rojo hasta 3 días y ámbar hasta 7", () => {
    const enDias = (dias: number) => new Date(Date.now() + dias * 86_400_000).toISOString();
    radarState.data = {
      items: [3, 7, 9].map((dias) =>
        tender({ id_externo: `LIC-${dias}`, titulo: `A ${dias}`, fecha_limite: enDias(dias) }),
      ),
    };

    renderRadar();

    expect(screen.getByText("3 d")).toHaveClass("text-[hsl(var(--urgency-critical))]");
    expect(screen.getByText("7 d")).toHaveClass("text-[hsl(var(--urgency-high))]");
    expect(screen.getByText("9 d")).toHaveClass("text-muted-foreground");
  });

  it("opens an opportunity and navigates to it", async () => {
    renderRadar();

    fireEvent.click(screen.getByRole("button", { name: "Abrir oportunidad para el equipo: Mantenimiento SAP" }));

    await waitFor(() => expect(push).toHaveBeenCalledWith("/oportunidades/7"));
    expect(createPursuit).toHaveBeenCalledWith({
      licitacion_id: "LIC-1",
      score_al_abrir: 87,
      banda_al_abrir: "Caliente",
      desglose_al_abrir: null,
    });
  });

  it("reports a failure to open instead of navigating", async () => {
    createPursuit.mockRejectedValueOnce(new Error("403"));

    renderRadar();
    fireEvent.click(screen.getByRole("button", { name: /^Abrir oportunidad para el equipo/ }));

    await waitFor(() => expect(createPursuit).toHaveBeenCalled());
    expect(useCreatePursuitMock).toHaveBeenCalledWith({ errorTitle: "No se pudo abrir la oportunidad" });
    // Un solo aviso: el global. La pantalla no añade el suyo.
    expect(toastError).not.toHaveBeenCalled();
    expect(push).not.toHaveBeenCalled();
  });

  it("lets a followed tender be unfollowed instead of re-added", () => {
    watchedItems.push({ id_externo: "LIC-1" });

    renderRadar();

    // Lo seguido sale de la bandeja y vive en su propio segmento.
    fireEvent.click(screen.getByRole("button", { name: /^Siguiendo\s*1$/ }));
    fireEvent.click(screen.getByRole("button", { name: "Dejar de seguir Mantenimiento SAP" }));

    expect(removeWatchlist).toHaveBeenCalledWith("LIC-1");
    expect(addWatchlist).not.toHaveBeenCalled();
  });

  it("dismisses a tender and can restore it", () => {
    renderRadar();
    expect(screen.getAllByText("Mantenimiento SAP").length).toBeGreaterThan(0);

    fireEvent.click(screen.getByRole("button", { name: "Descartar Mantenimiento SAP" }));
    expect(screen.queryByText("Mantenimiento SAP")).not.toBeInTheDocument();
    expect(screen.getByText("Bandeja al día")).toBeInTheDocument();

    // Restaurar todas vive en su bandeja: fuera de ella no se ofrece.
    expect(screen.queryByRole("button", { name: /Restaurar 1 descartada/ })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^Descartadas\s*1$/ }));

    // Pide confirmación con el recuento, y la escritura espera a que se cierre
    // el aviso con «Deshacer».
    fireEvent.click(screen.getByRole("button", { name: /Restaurar 1 descartada/ }));
    const dialogo = screen.getByRole("dialog", { name: "Restaurar la descartada" });
    fireEvent.click(within(dialogo).getByRole("button", { name: "Restaurar" }));
    expect(restoreMutate).not.toHaveBeenCalled();

    const opciones = toastCall.mock.calls.at(-1)?.[1] as { onAutoClose: () => void };
    act(() => opciones.onAutoClose());
    expect(restoreMutate).toHaveBeenCalledWith("LIC-1");
    fireEvent.click(screen.getByRole("button", { name: /^Bandeja/ }));
    expect(screen.getAllByText("Mantenimiento SAP").length).toBeGreaterThan(0);
  });

  it("exige motivo para el equipo y el aviso solo se activa si se elige una condición", () => {
    // En móvil no hay inspector: la opción va plegada en el desglose de la fila.
    decisiones = { ids: [], puede_decidir_equipo: true, historial: [] };
    renderRadar();
    fireEvent.click(screen.getByRole("button", { name: /Ver de qué está hecha la puntuación/ }));
    fireEvent.click(screen.getByText("Descartar con motivo"));
    fireEvent.click(screen.getByRole("checkbox", { name: "Descartar para todo el equipo" }));
    const guardar = screen.getByRole("button", { name: "Descartar para el equipo" });
    expect(guardar).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Motivo (visible para el equipo)"), { target: { value: "Falta tiempo" } });
    const condicion = screen.getByLabelText("Aviso en Radar si cambia");
    expect(condicion).toHaveValue("");
    fireEvent.change(condicion, { target: { value: "plazo" } });
    fireEvent.click(guardar);
    expect(dismissMutate).toHaveBeenCalledWith(
      expect.objectContaining({ equipo: true, motivo: "Falta tiempo", revisar_si: "plazo", idExterno: "LIC-1" }),
      expect.anything(),
    );
  });

  it("un cambio avisa sin restaurar y el miembro no puede revocar la decisión del equipo", () => {
    setDismissed(["LIC-1"]);
    decisiones = {
      ids: ["LIC-1"],
      puede_decidir_equipo: false,
      historial: [
        {
          id_externo: "LIC-1",
          titulo: "Soporte del padrón municipal",
          creado: "2026-10-01",
          equipo: true,
          vigente: true,
          cambio: true,
          revisar_si: "plazo",
          motivo: "Falta tiempo",
        },
        // Un expediente que ya no está en la base conserva su código.
        { id_externo: "LIC-9", titulo: null, creado: "2026-09-01", equipo: false, vigente: false, cambio: false },
      ],
    };
    renderRadar();
    // Desde cualquier bandeja se ve que hay algo que mirar; el historial, en la suya.
    expect(screen.queryByText("Historial de descartes")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^Descartadas.*con cambios por revisar/ }));
    // Con un cambio pendiente llega desplegado.
    expect(screen.getByText("Historial de descartes").closest("details")).toHaveAttribute("open");
    expect(screen.getByRole("link", { name: "Soporte del padrón municipal" })).toHaveAttribute(
      "href",
      "/detalle?lic=LIC-1",
    );
    expect(screen.getByRole("link", { name: "LIC-9" })).toBeInTheDocument();
    expect(screen.getByText(/Plazo: ha cambiado/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Restaurar/ })).toBeNull();
    expect(restoreMutate).not.toHaveBeenCalled();
  });

  it("persiste el descarte y ofrece deshacer en línea", () => {
    // El descarte ya no es de sesión: va a `/api/v1/radar/dismissals` y
    // sobrevive a la recarga, así que el copy deja de avisar de lo contrario.
    // El deshacer inmediato se conserva: sigue siendo la salida barata de un
    // clic equivocado, sin ir a buscar la acción masiva.
    renderRadar();
    fireEvent.click(screen.getByRole("button", { name: "Descartar Mantenimiento SAP" }));

    // El descarte sella el score que estaba en pantalla: sin él no se puede
    // saber si el Radar priorizó bien, y no se reconstruye después (v93).
    expect(dismissMutate).toHaveBeenCalledWith(
      {
        idExterno: "LIC-1",
        score: 87,
        banda: "Caliente",
        desglose: null,
      },
      expect.objectContaining({ onSuccess: expect.any(Function) }),
    );
    expect(toastCall).toHaveBeenCalledWith(
      "Señal descartada",
      expect.objectContaining({ action: expect.objectContaining({ label: "Deshacer" }) }),
    );

    // Deshacer devuelve la señal a la lista.
    const { action } = toastCall.mock.calls[0][1] as { action: { onClick: () => void } };
    act(() => action.onClick());
    expect(screen.getAllByText("Mantenimiento SAP").length).toBeGreaterThan(0);
  });

  it("surfaces a load failure as an alert", () => {
    radarState.data = undefined;
    radarState.error = new Error("backend caído");

    renderRadar();

    expect(screen.getByRole("alert")).toHaveTextContent("backend caído");
  });

  it("keeps the dismissed tender reachable in its own segment", () => {
    // Descartar no es borrar: la señal sigue estando, en otra bandeja.
    renderRadar();
    fireEvent.click(screen.getByRole("button", { name: "Descartar Mantenimiento SAP" }));

    fireEvent.click(screen.getByRole("button", { name: /^Descartadas\s*1$/ }));

    expect(screen.getAllByText("Mantenimiento SAP").length).toBeGreaterThan(0);
  });

  it("avisa cuando el backend dice que una señal del score no aportó", () => {
    // Una señal caída puntúa igual que una sin datos: todas las filas neutras
    // en esa dimensión, y el ranking sigue pareciendo sano. El aviso es lo que
    // impide que el usuario decida sobre un orden degradado sin saberlo.
    radarState.data = {
      items: [tender({ score: 61, band: "Atractiva" })],
      signals: { ...SIGNALS_SANAS, margen: "error" },
    };

    renderRadar();

    expect(screen.getByRole("status")).toHaveTextContent(/Score incompleto/);
    expect(screen.getByRole("status")).toHaveTextContent(/sin predicción de baja/);
  });

  it("la fila dice la acción solo cuando es propia de esa señal", () => {
    radarState.data = {
      items: [
        tender({ id_externo: "LIC-1", titulo: "Con aviso", fecha_limite: diaISOEnDias(40), risk_flags: ["x"] }),
        tender({ id_externo: "LIC-2", titulo: "Cierra pronto", fecha_limite: diaISOEnDias(4) }),
      ],
      signals: SIGNALS_SANAS,
    };

    renderRadar();

    expect(screen.queryByText("Revisar los avisos")).not.toBeInTheDocument();
    expect(screen.getByText("Revisar disponibilidad")).toBeInTheDocument();
  });

  it("junta todo lo que matiza la puntuación en una sola banda, con el detalle a un clic", () => {
    radarState.data = {
      items: [tender({})],
      signals: { ...SIGNALS_SANAS, competencia: "error", margen: "error", afinidad_origen: "ninguno" },
    };

    renderRadar();

    const banda = screen.getByRole("status");
    expect(banda).toHaveTextContent(
      /Score incompleto: no mide tu encaje · sin histórico de competencia · sin predicción de baja\./,
    );
    expect(screen.queryByRole("note")).not.toBeInTheDocument();
    expect(within(banda).getByRole("link", { name: "Completar mi perfil" })).toHaveAttribute("href", "/mi-perfil");
    expect(screen.getByText(/no mide si el trabajo encaja/)).not.toBeVisible();

    fireEvent.click(within(banda).getByRole("button", { name: "Ver detalle" }));

    expect(screen.getByText(/no mide si el trabajo encaja/)).toBeVisible();
    expect(within(banda).getByRole("button", { name: "Ocultar detalle" })).toHaveAttribute("aria-expanded", "true");
  });

  it("no avisa de nada cuando todas las señales están sanas", () => {
    renderRadar();

    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Completar mi perfil" })).not.toBeInTheDocument();
  });

  it("sin perfil dice que la puntuación no mide encaje y lleva a completarlo", () => {
    radarState.data = { items: [tender({})], signals: { ...SIGNALS_SANAS, afinidad_origen: "ninguno" } };

    renderRadar();

    expect(screen.getByRole("note")).toHaveTextContent(/no mide si el trabajo encaja con lo que haces/);
    expect(screen.getByRole("link", { name: "Completar mi perfil" })).toHaveAttribute("href", "/mi-perfil");
  });

  it("con el perfil caído no afirma que falte", () => {
    radarState.data = {
      items: [tender({})],
      signals: { ...SIGNALS_SANAS, afinidad_origen: "ninguno", perfil: "error" },
    };

    renderRadar();

    expect(screen.queryByRole("link", { name: "Completar mi perfil" })).not.toBeInTheDocument();
  });

  it("cuenta todas las descartadas del usuario, no solo las del top-24", () => {
    // El contador salía de intersectar los descartes con las 24 señales
    // recibidas, así que descartar algo que luego salía del ranking lo hacía
    // desaparecer también de su propio segmento.
    setDismissed(["FUERA-1", "FUERA-2", "FUERA-3"]);

    renderRadar();

    expect(screen.getByRole("button", { name: /^Descartadas\s*3$/ })).toBeInTheDocument();
  });

  it("dice si la banda que ordena la lista acierta, cuando hay con qué decirlo", () => {
    // S3.2: la métrica existía en `GET /pursuits/metrics` y su componente
    // estaba escrito y probado, pero ninguna pantalla lo montaba. Aquí se fija
    // que el Radar lo enseña — y que sin métrica no aparece nada, que es lo que
    // comprueban por omisión el resto de tests de este fichero.
    metricsState.data = {
      radar_quality: {
        minimo_por_banda: 10,
        ventana_desde: "2026-06-01T00:00:00Z",
        ventana_hasta: "2026-08-31T00:00:00Z",
        ventana_origen: "historico_observado",
        bandas: [
          {
            banda: "Caliente",
            abiertas: 16,
            cerradas: 12,
            ganadas: 8,
            perdidas: 4,
            resueltas: 12,
            precision: 8 / 12,
            tasa_cierre: 0.75,
            suficiente: true,
          },
        ],
        pursuits_con_banda: 21,
        pursuits_total: 40,
        cobertura_pct: 52.5,
      },
    };

    renderRadar();
    fireEvent.click(screen.getByRole("button", { name: "Acierto del Radar" }));

    expect(screen.getByText(/Precisión de la banda Caliente en tu organización/)).toBeInTheDocument();
    expect(screen.getByText("8/12")).toBeInTheDocument();
  });

  it("sin métrica de calidad no se ofrece el acierto", () => {
    renderRadar();

    expect(screen.queryByRole("button", { name: "Acierto del Radar" })).not.toBeInTheDocument();
  });

  it("ofrece la bandeja «Próximas» y no le inventa un contador mientras carga", () => {
    // T5. El stub de `@/lib/api-client` devuelve `{}` a cualquier
    // `fetchWithAuth`, así que aquí `/radar/proximas` no trae `total`: el
    // segmento tiene que decir «—» y no «0». Un cero afirma que no hay ninguna
    // compra anunciada, que es justo lo que todavía no se sabe.
    renderRadar();

    expect(screen.getByRole("button", { name: /^Próximas\s*—$/ })).toBeInTheDocument();
  });

  it("«Próximas» cambia de bandeja entera: ni score, ni orden, ni inspector", async () => {
    // No es un filtro sobre la misma lista. Son `PRE`/`CPM`, expedientes sin
    // pliego: no tienen score que ordenar ni ficha de señal que inspeccionar, y
    // ofrecer los controles de la otra bandeja prometería algo que no hacen.
    renderRadar();
    expect(screen.getByRole("combobox", { name: "Orden" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^Próximas/ }));

    expect(screen.queryByText("Mantenimiento SAP")).not.toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: "Orden" })).not.toBeInTheDocument();
    expect(screen.queryByText(/Selecciona una señal/)).not.toBeInTheDocument();
    expect(await screen.findByText(/todavía\s+no han salido a licitación/)).toBeInTheDocument();
  });

  it("avisa también cuando el importe se normaliza contra el histórico completo", () => {
    // El fallback global no es un fallo, pero cambia el significado del score:
    // la referencia deja de ser el mercado en el que se compite hoy.
    radarState.data = {
      items: [tender({ score: 61, band: "Atractiva" })],
      signals: { ...SIGNALS_SANAS, percentiles_fuente: "global" },
    };

    renderRadar();

    expect(screen.getByRole("status")).toHaveTextContent(/histórico completo/);
  });
});

/**
 * Foco y teclado. Aquí el riesgo no es cosmético: abrir una oportunidad crea un
 * pursuit en backend y navega, así que una fila equivocada no se deshace con un
 * Ctrl+Z. Lo que fijan estos tests es que el objeto de la acción sea el que el
 * usuario está mirando, y que las acciones ocultas no sean paradas de
 * tabulación fantasma.
 */
describe("RadarPage — foco y teclado", () => {
  function tresFilas() {
    radarState.data = {
      items: [
        tender({ id_externo: "LIC-1", titulo: "Fila uno" }),
        tender({ id_externo: "LIC-2", titulo: "Fila dos" }),
        tender({ id_externo: "LIC-3", titulo: "Fila tres" }),
      ],
      signals: SIGNALS_SANAS,
    };
  }

  /**
   * Simula el ancho `lg` (la tabla del Radar, `MQ_TABLA_RADAR`). jsdom no evalúa
   * media queries y el stub de `src/test/setup.ts` responde "no match" a todo,
   * que en esta página significa ficha móvil; la página consulta `matchMedia`
   * porque `inert` es un atributo y no se puede condicionar con un prefijo
   * responsive de Tailwind.
   *
   * Ojo: este ancho es `lg` **pero no `xl`**, así que es exactamente la franja
   * en la que el inspector se abre como `Sheet` y la fila activa gana el
   * disparador «Ver ficha».
   */
  function conAnchoDeTabla(): () => void {
    return conAnchoDePantalla(1024);
  }

  it("says there is no deadline when the tender has none", async () => {
    const restaurar = conAnchoDePantalla(1366);
    try {
      renderRadar();
      expect(await screen.findByText(/Sin fecha límite publicada/)).toBeInTheDocument();
    } finally {
      restaurar();
    }
  });

  it("CU-10: contrasta solo la señal solicitada y distingue otros cierres de las tareas", async () => {
    const restaurar = conAnchoDePantalla(1366);
    try {
      const limite = diaISOEnDias(8);
      radarState.data = {
        items: [
          tender({ fecha_limite: limite, explicacion: ["Encaja por CPV."], cpv: null }),
          tender({ id_externo: "LIC-2", titulo: "Otra señal" }),
        ],
      };
      renderRadar();
      const consultas = () => vi.mocked(fetchWithAuth).mock.calls.filter(([url]) => url.includes("/checklist"));
      expect(await screen.findByText("Encaja por CPV.")).toBeVisible();
      expect(consultas()).toHaveLength(0);
      fireEvent.click(screen.getByRole("button", { name: "Contrastar capacidad y agenda" }));
      expect(await screen.findByText(/ISO caducada/, {}, { timeout: 5000 })).toBeVisible();
      expect(screen.getByRole("link", { name: /Completar los datos de capacidad/ })).toHaveAttribute(
        "href",
        "/equipo?tab=organizacion#capacidad",
      );
      expect(screen.getByText(/Por comprobar: Solvencia/)).toBeVisible();
      expect(screen.getByText(/si una UTE podría/)).toBeVisible();
      expect(screen.getByRole("link", { name: "Otra oferta" })).toHaveAttribute("href", "/oportunidades/2");
      expect(screen.queryByText(/La misma|Una tarea/)).not.toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: "Seleccionar Otra señal" }));
      expect(screen.queryByText(/ISO caducada/)).not.toBeInTheDocument();
      expect(consultas()).toHaveLength(1);
    } finally {
      restaurar();
    }
  });

  /**
   * Simula una pantalla de `ancho` px: cada `(min-width: N)` casa si el ancho
   * llega. Así un test dice el ancho que mira y no qué consultas responden. Los
   * umbrales van en rem (como los de Tailwind), a 16 px la letra por defecto.
   */
  function conAnchoDePantalla(ancho: number): () => void {
    const original = window.matchMedia;
    const umbral = (query: string) => {
      const m = /min-width:\s*([\d.]+)(px|rem)/.exec(query);
      return m ? Number(m[1]) * (m[2] === "rem" ? 16 : 1) : Infinity;
    };
    window.matchMedia = ((query: string) => ({
      matches: umbral(query) <= ancho,
      media: query,
      onchange: null,
      addEventListener: () => {},
      removeEventListener: () => {},
      addListener: () => {},
      removeListener: () => {},
      dispatchEvent: () => false,
    })) as unknown as typeof window.matchMedia;
    return () => {
      window.matchMedia = original;
    };
  }

  it("CU-10: Intro abre la ficha de la fila enfocada, sin crear la oportunidad del equipo", () => {
    // Tabular hasta la séptima fila y pulsar Intro abría la primera: el atajo
    // vivía solo en el listener de `window`, que actúa sobre `selected`, y Tab
    // mueve el foco sin tocar `selected`.
    tresFilas();

    const { container } = renderRadar();
    // El control de la fila es la capa de selección, no la fila: desde C7.1 la
    // fila es un contenedor y el `role="button"` con botones dentro —que es lo
    // que axe llama `nested-interactive`— ya no existe.
    const filas = container.querySelectorAll<HTMLElement>('[data-slot="radar-fila-seleccion"]');
    act(() => filas[2].focus());

    // El keydown se dispara sobre la fila enfocada, como hace el navegador: de
    // ahí propaga hasta `window`, donde escucha el atajo global.
    fireEvent.keyDown(filas[2], { key: "Enter" });

    expect(fichaEnUrl()).toBe("LIC-3");
    expect(createPursuit).not.toHaveBeenCalled();
    expect(push).not.toHaveBeenCalled();
  });

  it("Intro sin foco en ninguna fila abre la ficha de la seleccionada", () => {
    const restaurar = conAnchoDeTabla();
    try {
      tresFilas();
      renderRadar();

      fireEvent.keyDown(document.body, { key: "j" });
      fireEvent.keyDown(document.body, { key: "Enter" });

      expect(fichaEnUrl()).toBe("LIC-2");
      expect(createPursuit).not.toHaveBeenCalled();
    } finally {
      restaurar();
    }
  });

  it("en ficha móvil los atajos no actúan: no se ve sobre qué fila lo harían", () => {
    tresFilas();
    renderRadar();

    expect(fireEvent.keyDown(document.body, { key: "x" })).toBe(true);
    expect(fireEvent.keyDown(document.body, { key: "Enter" })).toBe(true);

    expect(fichaEnUrl()).toBeNull();
    expect(screen.getByRole("button", { name: "Descartar Fila uno" })).toBeInTheDocument();
  });

  it("la ficha abierta desde la fila activa sigue a la selección", async () => {
    // Si no, se lee un expediente mientras S y X actúan sobre otro.
    const restaurar = conAnchoDeTabla();
    try {
      tresFilas();
      renderRadar("LIC-1");

      fireEvent.keyDown(document.body, { key: "j" });

      await waitFor(() => expect(onUrlUpdate).toHaveBeenCalled());
      expect(onUrlUpdate.mock.lastCall?.[0].searchParams.get("ver")).toBe("LIC-2");
    } finally {
      restaurar();
    }
  });

  it("al cargar con la ficha de una fila abierta, esa es la activa", () => {
    tresFilas();
    const { container } = renderRadar("LIC-3");

    expect(container.querySelector('[data-active="true"]')).toHaveTextContent("Fila tres");
  });

  it("si la fila sale de la lista sin tocarla, la ficha no cambia de expediente", async () => {
    // «Seguir» dentro de la ficha la saca de la bandeja: con la siguiente en su
    // sitio, «Abrir oportunidad» la creaba sobre un expediente que nadie pidió.
    tresFilas();
    const { container, rerender } = renderRadar("LIC-1");
    radarState.data = { ...radarState.data!, items: radarState.data!.items.slice(1) };
    rerender(arbol("LIC-1"));

    expect(container.querySelector('[data-active="true"]')).toHaveTextContent("Fila dos");
    await new Promise((resolver) => setTimeout(resolver, 100));
    expect(onUrlUpdate).not.toHaveBeenCalled();
  });

  it("al descartar la fila que se lee, la ficha pasa a la siguiente", async () => {
    const restaurar = conAnchoDeTabla();
    try {
      tresFilas();
      const { rerender } = renderRadar("LIC-1");
      fireEvent.keyDown(document.body, { key: "x" });
      // La escritura es optimista: la fila sale un poco después.
      radarState.data = { ...radarState.data!, items: radarState.data!.items.slice(1) };
      rerender(arbol("LIC-1"));

      await waitFor(() => expect(onUrlUpdate).toHaveBeenCalled());
      expect(onUrlUpdate.mock.lastCall?.[0].searchParams.get("ver")).toBe("LIC-2");
    } finally {
      restaurar();
    }
  });

  it("anclada, la ficha ocupa el sitio del inspector", async () => {
    const restaurar = conAnchoDePantalla(1366);
    try {
      tresFilas();
      const { unmount } = renderRadar();
      expect(await screen.findByText("Desglose de score")).toBeInTheDocument();
      unmount();

      renderRadar("LIC-1");
      expect(screen.queryByText("Desglose de score")).not.toBeInTheDocument();
    } finally {
      restaurar();
    }
  });

  it("Intro sobre otro botón de la página lo deja actuar en vez de abrir una oportunidad", () => {
    // El listener global solo se apartaba ante INPUT/TEXTAREA/contentEditable,
    // así que Intro en cualquier botón hacía `preventDefault()` —cancelándolo—
    // y abría un pursuit sobre la fila seleccionada.
    tresFilas();
    renderRadar();

    const filtro = screen.getByRole("button", { name: "Solo elegibles" });
    act(() => filtro.focus());
    const noCancelado = fireEvent.keyDown(filtro, { key: "Enter" });

    expect(noCancelado).toBe(true);
    expect(createPursuit).not.toHaveBeenCalled();
  });

  it("Intro sobre un botón de la fila no abre además la oportunidad", () => {
    // El `onKeyDown` de la fila también recibe lo que sube desde sus botones:
    // sin filtrar por `currentTarget`, Intro sobre «Descartar» descartaría y
    // abriría la oportunidad en el mismo gesto.
    tresFilas();
    renderRadar();

    const descartar = screen.getByRole("button", { name: "Descartar Fila uno" });
    act(() => descartar.focus());
    const noCancelado = fireEvent.keyDown(descartar, { key: "Enter" });

    expect(noCancelado).toBe(true);
    expect(createPursuit).not.toHaveBeenCalled();
  });

  it("las acciones ocultas de la tabla no son paradas de tabulación invisibles", () => {
    // 23 filas inactivas × 3 botones = 69 paradas sin foco visible (WCAG 2.4.7).
    // `lg:opacity-0` las esconde de la vista pero no del orden de tabulación.
    const restaurarAncho = conAnchoDeTabla();
    try {
      tresFilas();
      const { container } = renderRadar();
      const lista = container.querySelector('[data-slot="radar-lista"]')!;

      const enfocables = Array.from(lista.querySelectorAll("button")).filter(
        (boton) =>
          !boton.closest("[inert]") &&
          boton.tabIndex !== -1 &&
          // El disparador del desglose del score es visible en todas las filas
          // —es la explicación del número que ordena la bandeja— así que es una
          // parada legítima y no es lo que este test vigila. La capa de
          // selección de la fila (C7.1) es lo mismo: una parada por fila,
          // visible y con foco propio, que sustituye al `role="button"` que la
          // fila tenía antes. Lo que este test cuenta son las acciones.
          boton.dataset.slot !== "radar-score" &&
          boton.dataset.slot !== "radar-fila-seleccion",
      );

      // Solo los de la fila activa: descartar, seguir, ver ficha y abrir. El
      // cuarto es el disparador del `Sheet`, que solo existe entre `md` y `xl`
      // —justo el ancho que simula este stub— porque es la única franja en la
      // que el inspector no está anclado al lado de la lista.
      expect(enfocables).toHaveLength(4);
    } finally {
      restaurarAncho();
    }
  });

  it("«Ver ficha» existe donde el inspector es un panel, y no donde está anclado", () => {
    // Desde `xl` el inspector está al lado de la lista: un botón «Ver ficha»
    // sería un control que no lleva a ninguna parte.
    tresFilas();
    const restaurarAnclado = conAnchoDePantalla(1366);
    try {
      const { unmount } = renderRadar();
      expect(screen.queryByRole("button", { name: /^Ver ficha de / })).not.toBeInTheDocument();
      unmount();
    } finally {
      restaurarAnclado();
    }

    const restaurarAncho = conAnchoDeTabla();
    try {
      renderRadar();
      expect(screen.getAllByRole("button", { name: /^Ver ficha de / })).toHaveLength(3);
    } finally {
      restaurarAncho();
    }
  });

  it("en móvil tocar la fila abre la ficha del expediente, sin crear nada ni un icono aparte", () => {
    tresFilas();
    renderRadar();

    // Uno solo por fila, y es la capa: el nombre dice lo que hace el toque.
    const fila = screen.getByRole("button", { name: "Ver ficha de Fila dos" });
    expect(fila).toHaveAttribute("data-slot", "radar-fila-seleccion");
    expect(document.querySelector('[data-active][aria-current="true"]')).toBeNull();
    fireEvent.click(fila);

    expect(fichaEnUrl()).toBe("LIC-2");
    expect(createPursuit).not.toHaveBeenCalled();
  });

  it("«Ver ficha» abre el inspector como panel sobre la lista", async () => {
    // El criterio de S7.4: entre `md` y `xl` la ficha se lee sin salir de la
    // consola. El panel es un diálogo, así que se comprueba por su rol.
    const restaurarAncho = conAnchoDeTabla();
    try {
      tresFilas();
      renderRadar();
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
      expect(screen.queryByText("Desglose de score")).not.toBeInTheDocument();

      fireEvent.click(screen.getAllByRole("button", { name: /^Ver ficha de / })[1]);

      const panel = await screen.findByRole("dialog");
      // La ficha que se abre es la de la fila cuyo disparador se pulsó, no la
      // que estuviera seleccionada.
      await waitFor(() => expect(panel).toHaveTextContent("Fila dos"));
      expect(panel).toHaveTextContent("Desglose de score");
    } finally {
      restaurarAncho();
    }
  });

  it("entre md y lg es ficha, con «Ver ficha» en cada una y todas sus acciones alcanzables", async () => {
    // A 768 px, con el rail, la tabla no cabe (desbordaba 133 px): ahí va la
    // ficha. Pero el inspector sigue siendo un `Sheet`, así que la ficha gana el
    // disparador; y como sus acciones están a la vista, ninguna es `inert`.
    const restaurarAncho = conAnchoDePantalla(768);
    try {
      tresFilas();
      const { container } = renderRadar();
      const lista = container.querySelector('[data-slot="radar-lista"]')!;

      expect(lista.querySelector("[inert]")).toBeNull();
      expect(screen.getAllByRole("button", { name: /^Ver ficha de / })).toHaveLength(3);

      fireEvent.click(screen.getAllByRole("button", { name: /^Ver ficha de / })[2]);
      const panel = await screen.findByRole("dialog");
      await waitFor(() => expect(panel).toHaveTextContent("Fila tres"));
    } finally {
      restaurarAncho();
    }
  });

  it("en la ficha móvil las acciones de toda fila siguen siendo alcanzables", () => {
    // El bloque es visible por debajo de `lg` por decisión escrita: inertizarlo
    // ahí dejaría descartar y seguir fuera del alcance del teclado.
    tresFilas();
    const { container } = renderRadar();
    const lista = container.querySelector('[data-slot="radar-lista"]')!;

    const enfocables = Array.from(lista.querySelectorAll("button")).filter(
      (boton) =>
        !boton.closest("[inert]") &&
        boton.tabIndex !== -1 &&
        boton.dataset.slot !== "radar-score" &&
        // Ver el test de arriba: la capa de selección es la parada de la fila,
        // no una de sus acciones.
        boton.dataset.slot !== "radar-fila-seleccion",
    );

    // Descartar, seguir y abrir, en las tres filas: la ficha la abre la propia fila.
    expect(enfocables).toHaveLength(9);
  });
});

/**
 * Lo que se puede fijar del Radar en móvil **desde jsdom**, que no tiene
 * layout: no hay anchos, ni media queries, ni `getBoundingClientRect` real, así
 * que "no hay scroll horizontal a 375 px" y "el botón mide 36 px" solo se
 * pueden comprobar en un navegador — eso vive en `e2e/responsive.spec.ts`.
 *
 * Lo que sí se puede fijar aquí, y es lo que de verdad se rompe con el tiempo,
 * es la **forma**: que la ficha y la fila sigan siendo un solo árbol (nadie ha
 * duplicado la lista en dos ramas que puedan divergir), que las clases táctiles
 * existan en la base y no solo tras `lg:`, y que lo que se oculta esté oculto a
 * partir de `lg` (donde empieza la tabla) y no al revés. Son aserciones sobre clases, con todo lo que
 * eso tiene de proxy; se declaran como tal en vez de disfrazarse de test de
 * comportamiento.
 */
describe("RadarPage en móvil", () => {
  function clases(node: Element): string[] {
    return node.className.split(/\s+/).filter(Boolean);
  }

  it("una señal es una fila, no dos árboles que puedan divergir", () => {
    radarState.data = {
      items: [tender({ id_externo: "LIC-1" }), tender({ id_externo: "LIC-2" }), tender({ id_externo: "LIC-3" })],
      signals: SIGNALS_SANAS,
    };

    const { container } = renderRadar();

    // Si alguien resuelve el móvil con una segunda lista (`lg:hidden` + `hidden
    // lg:block`), aquí saldrían seis: la ficha y la fila dejan de tener una
    // única fuente y empiezan a divergir en silencio.
    expect(container.querySelectorAll("[data-active]")).toHaveLength(3);
    expect(container.querySelectorAll('[data-slot="radar-acciones"]')).toHaveLength(3);
  });

  it("las acciones de una fila no dependen de haberla seleccionado antes", () => {
    // En escritorio se revelan al seleccionar/hover, que en táctil convierte
    // descartar en dos toques. La ocultación tiene que vivir tras `lg:`, donde empieza la tabla.
    radarState.data = {
      items: [tender({ id_externo: "LIC-1" }), tender({ id_externo: "LIC-2" })],
      signals: SIGNALS_SANAS,
    };

    const { container } = renderRadar();
    const acciones = container.querySelectorAll('[data-slot="radar-acciones"]');
    const inactiva = acciones[1];

    expect(clases(inactiva)).toContain("lg:opacity-0");
    expect(clases(inactiva)).toContain("lg:pointer-events-none");
    expect(clases(inactiva)).not.toContain("opacity-0");
    expect(clases(inactiva)).not.toContain("pointer-events-none");
  });

  it("el descarte y el «Abrir» se dimensionan para el pulgar antes de encogerse", () => {
    renderRadar();

    // 36×36 en la base; los 26 px de la consola quedan tras `lg:`. El mínimo de
    // WCAG 2.5.8 son 24×24, que se cumple en ambos, pero se falla con el dedo.
    const descartar = screen.getByRole("button", { name: "Descartar Mantenimiento SAP" });
    expect(clases(descartar)).toEqual(expect.arrayContaining(["h-9", "w-9", "lg:h-6.5", "lg:w-6.5"]));

    const seguir = screen.getByRole("button", { name: "Seguir Mantenimiento SAP" });
    expect(clases(seguir)).toEqual(expect.arrayContaining(["h-9", "w-9", "lg:h-6.5", "lg:w-6.5"]));

    const abrir = screen.getByRole("button", { name: /^Abrir oportunidad para el equipo/ });
    // En móvil se lee entero: la pista que lo aclara no existe en táctil.
    expect(abrir).toHaveTextContent("Abrir oportunidad");
    expect(clases(abrir)).toEqual(expect.arrayContaining(["h-9", "lg:h-6.5"]));
  });

  it("la cabecera de columnas no se cuela en la ficha, donde no hay columnas", () => {
    const { container } = renderRadar();
    const cabecera = container.querySelector('[data-slot="radar-cabecera"]');

    expect(cabecera).not.toBeNull();
    expect(clases(cabecera!)).toContain("hidden");
    expect(clases(cabecera!)).toContain("lg:grid");
    // La rejilla entera es de escritorio: ni una columna sin prefijo.
    expect(clases(cabecera!).filter((c) => c.startsWith("grid-cols-"))).toHaveLength(0);
  });
});
