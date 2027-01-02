import * as React from "react";
import { describe, it, expect, vi, beforeAll, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, act, within } from "@testing-library/react";
import { withNuqsTestingAdapter, type OnUrlUpdateFunction } from "nuqs/adapters/testing";
import type { RadarTender, ScoringSignals } from "@/hooks/use-radar";
import { apiGet, fetchWithAuth } from "@/lib/api-client";
import { diaISOEnDias } from "@/lib/utils";
import { conProveedores } from "@/test/proveedores";
import { accionRadar, RadarDecision } from "../_components/radar-decision";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

const { toast } = vi.hoisted(() => ({ toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn() }) }));
vi.mock("@/lib/toast", () => ({ toast }));

const createPursuit = vi.fn().mockResolvedValue({ id: 7, organization_id: 3 });
const metricsState: { data?: { radar_quality: unknown } } = {};
vi.mock("@/hooks/use-pursuits", () => {
  const cita = { kind: "pursuit", due_kind: "plazo", dias_restantes: 8 };
  const agenda = [
    { ...cita, licitacion_id: "LIC-1", pursuit_id: 1, titulo: "La misma" },
    { ...cita, licitacion_id: "OTRA", pursuit_id: 2, titulo: "Otra oferta" },
    { ...cita, due_kind: "accion", licitacion_id: "ACC", pursuit_id: 3, titulo: "Una tarea" },
  ];
  return {
    useCreatePursuit: () => ({ mutateAsync: createPursuit, isPending: false }),
    useExpedientesAbiertos: () => [],
    usePursuitMetrics: () => metricsState,
    usePipelineAgenda: () => ({ data: { items: agenda } }),
  };
});

const addWatchlist = vi.fn();
const removeWatchlist = vi.fn();
const watchedItems: Array<{ id_externo: string }> = [];
vi.mock("@/hooks/use-watchlist-items", () => ({
  useAddWatchlistItem: () => ({ mutate: addWatchlist, isPending: false }),
  useRemoveWatchlistItem: () => ({ mutate: removeWatchlist, isPending: false }),
  useWatchlistItems: () => ({ data: watchedItems }),
}));

const rol = vi.hoisted(() => ({ activo: "member" }));
vi.mock("@/hooks/use-organization", () => ({
  useOrganizationStore: (selector: (s: unknown) => unknown) => selector({ setActiveOrganizationId: vi.fn() }),
  useActiveOrganizationId: () => null,
  organizacionResuelta: (id: number | null | undefined) => id !== undefined,
  useRolActivo: () => rol.activo,
  usePuedeEscribir: () => rol.activo !== "viewer",
}));
vi.mock("@/hooks/use-etiquetas", () => ({
  useEtiquetas: () => ({ data: [] }),
  useEtiquetasDe: () => ({ data: {}, isLoading: false }),
}));

const SIGNALS_SANAS: ScoringSignals = {
  competencia: "ok",
  margen: "ok",
  margen_origen: "modelo",
  percentiles_fuente: "universo_vivo",
  afinidad_metodo: "keyword_cpv_fallback",
  afinidad_origen: "perfil",
  perfil: "ok",
  senal_tecnica: "ok",
  anulacion_organo: "ok",
};

const radarState = {
  data: undefined as
    | {
        items: RadarTender[];
        signals?: ScoringSignals | null;
        total?: number;
        reglasActivas?: number | null;
        terminosPerfil?: number | null;
      }
    | undefined,
  isLoading: false,
  error: null as unknown,
  refetch: vi.fn(),
};

// El triaje es server-side. El stub replica la ida y vuelta con un store
// suscribible: mutar un array suelto no volvería a pintar, y la invalidación sí.
let dismissedIds: string[] = [];
let decisiones: { ids: string[]; puede_decidir_equipo: boolean; historial: object[] } | undefined;
const oyentes = new Set<() => void>();
function setDismissed(next: string[]) {
  dismissedIds = next;
  oyentes.forEach((avisar) => avisar());
}
const suscribir = (avisar: () => void) => {
  oyentes.add(avisar);
  return () => void oyentes.delete(avisar);
};
const dismissMutate = vi.fn(({ idExterno }: { idExterno: string }, opciones?: { onSuccess?: () => void }) => {
  setDismissed([...dismissedIds, idExterno]);
  opciones?.onSuccess?.();
});
const restoreMutate = vi.fn((id: string) => setDismissed(dismissedIds.filter((current) => current !== id)));

vi.mock("@/hooks/use-radar", async (importOriginal) => {
  // «Descartadas» y «Siguiendo» se hidratan por ids, aparte del ranking.
  const porIds = (ids: string[], enabled: boolean) => ({
    items: enabled ? (radarState.data?.items ?? []).filter((t) => ids.includes(t.id_externo)) : [],
    isLoading: false,
  });
  return {
    ...(await importOriginal<typeof import("@/hooks/use-radar")>()),
    useRadar: () => radarState,
    useRadarDismissals: () => ({ data: React.useSyncExternalStore(suscribir, () => dismissedIds), decisiones }),
    useRadarDismissedTenders: porIds,
    useRadarFollowedTenders: porIds,
    useDismissRadarTender: () => ({ mutate: dismissMutate }),
    useRestoreRadarTender: () => ({ mutate: restoreMutate }),
  };
});

vi.mock("@/lib/api-client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api-client")>()),
  fetchWithAuth: vi.fn(async (url: string) => {
    if (url.includes("/competencia-esperada")) {
      return {
        licitacion_id: "ES-1",
        ofertas: { ventana_meses: 24, sin_datos: "Ningún expediente comparable publica sus ofertas." },
        rivales: { ventana_meses: 36, items: [], sin_datos: "Ninguna adjudicación en el segmento." },
        calculado_en: "2026-10-01T00:00:00+00:00",
      };
    }
    if (url.includes("/checklist")) {
      const familia = (nombre: string, etiqueta: string, veredicto: string, motivo?: string) => ({
        familia: nombre,
        etiqueta,
        veredicto,
        items: [{ veredicto, motivo }],
      });
      return {
        requisitos_extraidos: 2,
        no_cumple: 1,
        desconocido_extraidos: 1,
        familias: [
          familia("certificaciones", "Certificaciones", "no_cumple", "ISO caducada"),
          familia("solvencia", "Solvencia", "desconocido"),
        ],
      };
    }
    return {};
  }),
  // Aquí solo la usa «Subcontratas»: el ranking va doblado en `use-radar`.
  apiGet: vi.fn(async () => ({
    items: [],
    total: 0,
    terminos_perfil: 1,
    identidad_conocida: true,
    importe_minimo: 300000,
    dias: 90,
  })),
}));

const ambito = vi.hoisted(() => ({ tecnologias: [] as string[], equipo: null as string | null | undefined }));
vi.mock("@/lib/filters", () => ({
  useFilters: () => ({ tecnologias: ambito.tecnologias }),
  useWithFilters: () => (path: string) => `${path}?ambito`,
}));
vi.mock("@/hooks/use-ambito-equipo", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-ambito-equipo")>()),
  useAmbitoEquipo: () => ambito.equipo,
}));

vi.mock("../../equipo/_components/pedir-tecnologias", () => ({
  PedirTecnologias: ({ onGuardado }: { onGuardado: () => void }) => (
    <button type="button" onClick={onGuardado}>
      guardar lo que vende
    </button>
  ),
}));

// `page.tsx` solo envuelve esta vista en servidor con el prefetch.
import { RadarView } from "../_components/radar-view";

const onUrlUpdate = vi.fn<OnUrlUpdateFunction>();

/** Lo que trae la URL: `ver`, la ficha flotante abierta; `alertas` y `para_ti`, los filtros que ponen los enlaces. */
function renderRadar(searchParams: { ver?: string; alertas?: string; para_ti?: string } = {}) {
  const Nuqs = withNuqsTestingAdapter({ searchParams, onUrlUpdate, hasMemory: true });
  const Proveedores = conProveedores();
  return render(<RadarView />, {
    wrapper: ({ children }) => (
      <Nuqs>
        <Proveedores>{children}</Proveedores>
      </Nuqs>
    ),
  });
}

const ABRIR = "Abrir oportunidad para el equipo: Mantenimiento SAP";
/** La ficha que `abrirFicha` dejó en la URL. */
const fichaEnUrl = () => new URLSearchParams(window.location.search).get("ver");

function tender(overrides: Partial<RadarTender> = {}): RadarTender {
  return {
    id_externo: "LIC-1",
    titulo: "Mantenimiento SAP",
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

const pulsar = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));

const matchMediaOriginal = window.matchMedia;

/**
 * Simula una pantalla de `ancho` px: cada `(min-width: N)` casa si el ancho
 * llega (jsdom no evalúa media queries). Los umbrales van en rem, a 16 px.
 */
function conAnchoDePantalla(ancho: number) {
  window.matchMedia = ((query: string) => {
    const m = /min-width:\s*([\d.]+)(px|rem)/.exec(query);
    const umbral = m ? Number(m[1]) * (m[2] === "rem" ? 16 : 1) : Infinity;
    return { ...matchMediaOriginal(query), matches: umbral <= ancho };
  }) as typeof window.matchMedia;
}

// Entra por `next/dynamic`: su import en frío, fuera del plazo de cada test.
beforeAll(async () => {
  await import("../_components/restaurar-descartadas");
}, 120_000);

beforeEach(() => {
  rol.activo = "member";
  setDismissed([]);
  decisiones = undefined;
  radarState.data = { items: [tender()], signals: SIGNALS_SANAS };
  radarState.error = null;
  watchedItems.length = 0;
  metricsState.data = undefined;
  ambito.tecnologias = [];
  ambito.equipo = null;
  window.history.replaceState(null, "", "/radar");
});

afterEach(() => {
  window.matchMedia = matchMediaOriginal;
});

describe("qué hacer con la señal", () => {
  it("retira el contraste al llegar la hora de cierre, pero no supone una hora si falta", () => {
    vi.useFakeTimers({ now: new Date("2026-07-14T23:29:59Z") });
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
  });

  // Un score alto no se toma por un requisito cumplido.
  it.each<[number | null, Partial<RadarTender>, string]>([
    [0, { risk_flags: ["fuera_de_rango"] }, "Confirmar la hora de cierre"],
    [12, { risk_flags: ["fuera_de_rango"] }, "Revisar el presupuesto"],
    [2, { estado: "ADJ" }, "Consultar el resultado"],
    [null, {}, "Confirmar el plazo"],
    [4, {}, "Revisar disponibilidad"],
  ])("a %s días y con %o la acción es «%s»", (dias, señal, accion) => {
    expect(accionRadar(tender(señal), dias).accion).toBe(accion);
  });

  it("la acción explica su motivo", () => {
    expect(accionRadar(tender({ risk_flags: ["fuera_de_rango"] }), 12).motivo).toContain("fuera del rango");
  });
});

describe("RadarPage", () => {
  it.each<[string, Partial<RadarTender>, string, string]>([
    ["la banda que puntuó el backend", {}, "Caliente", "Sin puntuar"],
    // Puntuada sin banda legible no es «sin puntuar».
    ["el score aunque la banda venga vacía", { score: 61, band: "" }, "61", "Sin puntuar"],
    ["«Sin puntuar» si no hay score", { score: undefined, band: undefined }, "Sin puntuar", "Caliente"],
    [
      "la cuenta atrás del plazo",
      { fecha_limite: new Date(Date.now() + 10 * 86_400_000).toISOString() },
      "10 d",
      "Sin puntuar",
    ],
  ])("enseña %s", (_caso, señal, visible, ausente) => {
    radarState.data = { items: [tender(señal)] };
    renderRadar();

    expect(screen.getAllByText(visible).length).toBeGreaterThan(0);
    expect(screen.queryByText(ausente)).not.toBeInTheDocument();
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

    fireEvent.change(screen.getByRole("combobox", { name: "Orden" }), { target: { value: "importe" } });

    expect(titulos()).toEqual(["Ver ficha de Más cara", "Ver ficha de Mejor puntuada"]);
  });

  it("declara el alcance de la lista y dónde están las demás, con el mismo ámbito", () => {
    radarState.data = { items: [tender()], signals: SIGNALS_SANAS, total: 765 };
    renderRadar();

    expect(screen.getByText("Las 1 mejores de 765")).toBeInTheDocument();
    // El recuento de la pestaña es lo cargado: el «+» dice que hay más detrás.
    expect(screen.getByRole("button", { name: "Bandeja 1+" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Todas 1+" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Todas en Licitaciones" })).toHaveAttribute("href", "/detalle?ambito");

    // «Siguiendo» se carga por id: su lista no es el principio de ningún ranking.
    pulsar(/^Siguiendo/);
    expect(screen.queryByText(/mejores de/)).not.toBeInTheDocument();
  });

  it("si el ranking cabe entero, lo dice y cuenta sin «+»", () => {
    radarState.data = { items: [tender()], signals: SIGNALS_SANAS, total: 1 };
    renderRadar();

    expect(screen.getByText("Todas las que quedan por revisar")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Bandeja 1" })).toBeInTheDocument();
    // «Todas» trae además lo que ya es oportunidad: hasta pedirla no se sabe cuántas son.
    pulsar("Todas —");
    expect(screen.getByText("El ranking entero, sin las descartadas")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Todas 1" })).toBeInTheDocument();
  });

  it("CU-10: lo que ya es oportunidad dice su fase y lleva a ella, sin crear otra", () => {
    radarState.data = {
      items: [
        tender({ pursuit_id: 12, pursuit_status: "preparing" }),
        tender({ id_externo: "LIC-2", titulo: "Libre" }),
      ],
      signals: SIGNALS_SANAS,
    };
    renderRadar();

    expect(screen.getByText("Preparando oferta")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Ver oportunidad de Mantenimiento SAP" })).toHaveAttribute(
      "href",
      "/oportunidades/12",
    );
    expect(screen.queryByRole("button", { name: ABRIR })).toBeNull();
    expect(screen.getByRole("button", { name: "Abrir oportunidad para el equipo: Libre" })).toBeInTheDocument();
  });

  it("anclado, la fila lee y el inspector crea", async () => {
    conAnchoDePantalla(1366);
    renderRadar();

    expect(screen.queryByRole("button", { name: ABRIR })).toBeNull();
    pulsar("Ver ficha de Mantenimiento SAP");
    expect(fichaEnUrl()).toBe("LIC-1");
    expect(createPursuit).not.toHaveBeenCalled();
    expect(await screen.findByRole("button", { name: "Abrir oportunidad" })).toBeInTheDocument();
  });

  it("el inspector dice el órgano y el importe una vez, arriba, y no repite la cifra del score", async () => {
    conAnchoDePantalla(1366);
    radarState.data = {
      items: [
        tender({ risk_flags: ["fuera_de_rango"], explicacion: ["Puntúa 87 sobre 100.", "Encaja por CPV."], cpv: null }),
      ],
      signals: SIGNALS_SANAS,
    };
    const { container } = renderRadar();
    const inspector = container.querySelector("aside")!;
    await waitFor(() => expect(inspector).toHaveTextContent("Encaja por CPV."));

    expect(within(inspector).getAllByText("Ayuntamiento de Madrid")).toHaveLength(1);
    // Con avisos de riesgo el estado se aparta; el importe, no.
    expect(within(inspector).getAllByText(/250\.000/)).toHaveLength(1);
    expect(inspector).not.toHaveTextContent("Puntúa 87 sobre 100.");
  });

  it("si ya sigues todas las que llegaron recortadas, no dice que la bandeja esté al día", () => {
    watchedItems.push({ id_externo: "LIC-1" });
    radarState.data = { items: [tender()], signals: SIGNALS_SANAS, total: 765 };
    const { unmount } = renderRadar({ alertas: "1" });
    expect(screen.getByText("Quedan más de tus alertas, con menos puntuación.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Ver todo el Radar" })).toBeInTheDocument();
    unmount();

    renderRadar();
    expect(screen.getByText("Ya has revisado las 1 mejores")).toBeInTheDocument();
    expect(screen.queryByText("Bandeja al día")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Bandeja 0" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Ver todas en Licitaciones" })).toHaveAttribute("href", "/detalle?ambito");
  });

  it("«De mis alertas» se pone desde la barra, y queda en la URL", async () => {
    renderRadar();
    pulsar("De mis alertas");

    expect(screen.getByRole("button", { name: "De mis alertas" })).toHaveAttribute("aria-pressed", "true");
    await waitFor(() => expect(onUrlUpdate).toHaveBeenCalled());
    expect(onUrlUpdate.mock.lastCall?.[0].searchParams.get("alertas")).toBe("1");
    expect(screen.queryByText("El ranking entero, sin las descartadas")).not.toBeInTheDocument();
  });

  it("con «De mis alertas» dice cuántas quedan fuera del corte", () => {
    const dos = [tender(), tender({ id_externo: "LIC-2", titulo: "Soporte SAP" })];
    radarState.data = { items: dos, signals: SIGNALS_SANAS, total: 130, reglasActivas: 2 };
    renderRadar({ alertas: "1" });

    expect(screen.getByText(/Las 2 mejores de 130/)).toBeInTheDocument();
  });

  it("vacío con «De mis alertas»: distingue no tener reglas de haberlo revisado todo", () => {
    const vacio = { items: [], signals: SIGNALS_SANAS, total: 0 };
    radarState.data = { ...vacio, reglasActivas: 0 };
    const { unmount } = renderRadar({ alertas: "1" });
    expect(screen.getByText("No tienes ninguna regla activa")).toBeInTheDocument();
    unmount();

    radarState.data = { ...vacio, reglasActivas: 2 };
    renderRadar({ alertas: "1" });
    expect(screen.getByText("Nada por revisar de tus alertas")).toBeInTheDocument();
    pulsar("Ver todo el Radar");
    expect(screen.getByText("Bandeja al día")).toBeInTheDocument();
  });

  it("vacío con el equipo acotando: dice a qué acota y dónde está el resto, y no que esté al día", () => {
    ambito.equipo = "SAP · País Vasco";
    radarState.data = { items: [], signals: null, total: 0, reglasActivas: 2, terminosPerfil: 4 };
    const { unmount } = renderRadar();
    expect(screen.getByText("Nada por revisar en el ámbito de tu equipo")).toBeInTheDocument();
    expect(screen.getByText("SAP · País Vasco")).toBeInTheDocument();
    expect(screen.queryByText("Bandeja al día")).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Ver todas en Licitaciones" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Cambiarlo en Equipo › Empresa" })).toBeInTheDocument();
    unmount();

    const paraTi = renderRadar({ para_ti: "1" });
    expect(screen.getByText("SAP · País Vasco")).toBeInTheDocument();
    paraTi.unmount();

    // En las alertas y con una tecnología elegida a mano la API no aplica ese recorte.
    const alertas = renderRadar({ alertas: "1" });
    expect(screen.queryByText("SAP · País Vasco")).not.toBeInTheDocument();
    alertas.unmount();
    ambito.tecnologias = ["ORACLE"];
    renderRadar();
    expect(screen.getByText("Bandeja al día")).toBeInTheDocument();
  });

  it("vacío por «Solo elegibles»: no culpa al ámbito del equipo, y el botón quita el filtro", () => {
    ambito.equipo = "SAP";
    radarState.data = { items: [], signals: null, total: 0 };
    renderRadar();
    pulsar("Solo elegibles");
    expect(screen.getByText("Nada con los filtros puestos")).toBeInTheDocument();
    expect(screen.queryByText("Nada por revisar en el ámbito de tu equipo")).not.toBeInTheDocument();
    pulsar("Ver todo el Radar");
    expect(screen.getByRole("button", { name: "Solo elegibles" })).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByText("Nada por revisar en el ámbito de tu equipo")).toBeInTheDocument();
  });

  it("vacío sin saber si el equipo acota: no dice que esté al día", () => {
    ambito.equipo = undefined;
    radarState.data = { items: [], signals: null, total: 0 };
    renderRadar();
    expect(screen.getByText("Nada por revisar")).toBeInTheDocument();
    expect(screen.queryByText("Bandeja al día")).not.toBeInTheDocument();
  });

  it("con señales, la cabecera dice a qué acota el equipo", () => {
    ambito.equipo = "SAP";
    renderRadar();
    expect(screen.getByText("Tu equipo acota el Radar: SAP.")).toBeInTheDocument();
  });

  it("CU-17: «Para ti» se pone desde la barra, y queda en la URL", async () => {
    renderRadar();
    pulsar("Para ti");

    expect(screen.getByRole("button", { name: "Para ti" })).toHaveAttribute("aria-pressed", "true");
    await waitFor(() => expect(onUrlUpdate).toHaveBeenCalled());
    expect(onUrlUpdate.mock.lastCall?.[0].searchParams.get("para_ti")).toBe("1");
    expect(screen.getByText("Todas las que son para ti")).toBeInTheDocument();
  });

  it("vacío con «Para ti»: distingue no tener perfil de haberlo revisado todo", () => {
    const vacio = { items: [], signals: null, total: 0, reglasActivas: 2 };
    radarState.data = { ...vacio, terminosPerfil: 0 };
    const { unmount } = renderRadar({ para_ti: "1" });
    expect(screen.getByText("Tu perfil no dice qué buscas")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Mi perfil" })).toHaveAttribute("href", "/mi-perfil");
    unmount();

    radarState.data = { ...vacio, terminosPerfil: 4 };
    renderRadar({ para_ti: "1", alertas: "1" });
    expect(screen.getByText("Nada de tus alertas que sea para ti")).toBeInTheDocument();
    // Un solo botón quita los dos filtros: con uno puesto seguiría sin verse todo.
    pulsar("Ver todo el Radar");
    expect(screen.getByText("Bandeja al día")).toBeInTheDocument();
  });

  it("tiñe el plazo con los cortes de la ficha: rojo hasta 3 días y ámbar hasta 7", () => {
    const items = [3, 7, 9].map((dias) =>
      tender({ id_externo: `LIC-${dias}`, titulo: `A ${dias}`, fecha_limite: diaISOEnDias(dias) }),
    );
    radarState.data = { items, signals: SIGNALS_SANAS };
    renderRadar();

    expect(screen.getByText("3 d")).toHaveClass("text-[hsl(var(--urgency-critical))]");
    expect(screen.getByText("7 d")).toHaveClass("text-[hsl(var(--urgency-high))]");
    expect(screen.getByText("9 d")).toHaveClass("text-muted-foreground");
  });

  it("«Abrir» crea la oportunidad con el score sellado y navega a ella", async () => {
    renderRadar();
    pulsar(ABRIR);

    await waitFor(() => expect(push).toHaveBeenCalledWith("/oportunidades/7"));
    expect(createPursuit).toHaveBeenCalledWith({
      licitacion_id: "LIC-1",
      score_al_abrir: 87,
      banda_al_abrir: "Caliente",
      desglose_al_abrir: null,
    });
  });

  it("lo seguido sale de la bandeja a su segmento, y ahí se deja de seguir", () => {
    watchedItems.push({ id_externo: "LIC-1" });
    renderRadar();

    pulsar(/^Siguiendo\s*1$/);
    pulsar("Dejar de seguir Mantenimiento SAP");

    expect(removeWatchlist).toHaveBeenCalledWith("LIC-1");
    expect(addWatchlist).not.toHaveBeenCalled();
  });

  it("con el rol de solo lectura se lee y se sigue, pero ni se descarta ni se abre, tampoco con su tecla", () => {
    rol.activo = "viewer";
    conAnchoDePantalla(1024);
    renderRadar();
    for (const nombre of [ABRIR, "Descartar Mantenimiento SAP"])
      expect(screen.queryByRole("button", { name: nombre })).toBeNull();
    expect(screen.queryByText("descartar")).toBeNull();
    for (const nombre of ["Ver ficha de Mantenimiento SAP", "Seguir Mantenimiento SAP"])
      expect(screen.getByRole("button", { name: nombre })).toBeInTheDocument();

    fireEvent.keyDown(document.body, { key: "x" });
    expect(dismissMutate).not.toHaveBeenCalled();
    fireEvent.keyDown(document.body, { key: "s" });
    expect(addWatchlist).toHaveBeenCalledTimes(1);
  });

  it("con el rol de solo lectura, en el móvil la fila abre la ficha y la puntuación no deja descartar", () => {
    rol.activo = "viewer";
    decisiones = { ids: [], puede_decidir_equipo: false, historial: [] };
    renderRadar();
    pulsar("87 Caliente: ver de qué está hecha la puntuación");
    expect(screen.getByText("Cómo se compone esta puntuación")).toBeInTheDocument();
    expect(screen.queryByText("Descartar con motivo")).toBeNull();

    // Uno solo: la fila entera ya es ese botón.
    fireEvent.click(screen.getByRole("button", { name: "Ver ficha de Mantenimiento SAP", hidden: true }));
    expect(fichaEnUrl()).toBe("LIC-1");
  });

  it("descartar sella el score que estaba en pantalla y se deshace en línea", () => {
    renderRadar();
    pulsar("Descartar Mantenimiento SAP");

    expect(screen.queryByText("Mantenimiento SAP")).not.toBeInTheDocument();
    expect(screen.getByText("Bandeja al día")).toBeInTheDocument();
    expect(dismissMutate).toHaveBeenCalledWith(
      { idExterno: "LIC-1", score: 87, banda: "Caliente", desglose: null },
      expect.objectContaining({ onSuccess: expect.any(Function) }),
    );
    expect(toast).toHaveBeenCalledWith(
      "Señal descartada",
      expect.objectContaining({ action: expect.objectContaining({ label: "Deshacer" }) }),
    );

    act(() => toast.mock.calls[0][1].action.onClick());
    expect(screen.getAllByText("Mantenimiento SAP").length).toBeGreaterThan(0);
  });

  it("lo descartado sigue en su segmento, y restaurar todo pide confirmación", async () => {
    renderRadar();
    pulsar("Descartar Mantenimiento SAP");
    // «Restaurar» vive en su bandeja: fuera de ella no se ofrece.
    expect(screen.queryByRole("button", { name: /Restaurar 1 descartada/ })).not.toBeInTheDocument();
    pulsar(/^Descartadas\s*1$/);
    expect(screen.getAllByText("Mantenimiento SAP").length).toBeGreaterThan(0);

    pulsar(/Restaurar 1 descartada/);
    const dialogo = await screen.findByRole("dialog", { name: "Restaurar la descartada" });
    fireEvent.click(within(dialogo).getByRole("button", { name: "Restaurar" }));
    // La escritura espera a que se cierre el aviso con «Deshacer».
    expect(restoreMutate).not.toHaveBeenCalled();
    act(() => toast.mock.calls.at(-1)![1].onAutoClose());
    expect(restoreMutate).toHaveBeenCalledWith("LIC-1");

    pulsar(/^Bandeja\s*1$/);
    expect(screen.getAllByText("Mantenimiento SAP").length).toBeGreaterThan(0);
  });

  it("lo pospuesto lo dice en su fila y se restaura ahí, sin que X lo descarte para siempre", () => {
    setDismissed(["LIC-1"]);
    const decision = { id_externo: "LIC-1", creado: "2026-12-01", equipo: false, vigente: true };
    decisiones = {
      ids: ["LIC-1"],
      puede_decidir_equipo: false,
      historial: [{ ...decision, accion: "posponer", hasta: "2027-01-20T10:00:00Z" }],
    };
    renderRadar();
    pulsar(/^Descartadas\s*1$/);
    expect(screen.getAllByText(/^Pospuesta hasta 20/).length).toBeGreaterThan(0);
    expect(screen.queryByRole("button", { name: "Descartar Mantenimiento SAP" })).not.toBeInTheDocument();

    fireEvent.keyDown(document.body, { key: "x" });
    expect(dismissMutate).not.toHaveBeenCalled();

    pulsar("Restaurar: Mantenimiento SAP");
    expect(restoreMutate).toHaveBeenCalledWith("LIC-1");
  });

  it("cuenta todas las descartadas del usuario, no solo las del top-24", () => {
    setDismissed(["FUERA-1", "FUERA-2", "FUERA-3"]);
    renderRadar();

    expect(screen.getByRole("button", { name: /^Descartadas\s*3$/ })).toBeInTheDocument();
  });

  it("exige motivo para el equipo y el aviso solo se activa si se elige una condición", () => {
    // En móvil no hay inspector: la opción va plegada en el desglose de la fila.
    decisiones = { ids: [], puede_decidir_equipo: true, historial: [] };
    renderRadar();
    // El nombre empieza por lo que se ve (WCAG 2.5.3).
    pulsar("87 Caliente: ver de qué está hecha la puntuación");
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
    const decision = { id_externo: "LIC-1", creado: "2026-10-01", equipo: true, vigente: true, motivo: "Falta tiempo" };
    decisiones = {
      ids: ["LIC-1"],
      puede_decidir_equipo: false,
      historial: [
        { ...decision, titulo: "Soporte del padrón municipal", cambio: true, revisar_si: "plazo" },
        // Un expediente que ya no está en la base conserva su código.
        { id_externo: "LIC-9", titulo: null, creado: "2026-09-01", equipo: false, vigente: false, cambio: false },
      ],
    };
    renderRadar();
    // Desde cualquier bandeja se ve que hay algo que mirar; el historial, en la suya.
    expect(screen.queryByText("Historial de descartes")).not.toBeInTheDocument();
    pulsar(/^Descartadas.*con cambios por revisar/);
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

  it("un fallo de carga sale como alerta", () => {
    radarState.data = undefined;
    radarState.error = new Error("backend caído");
    renderRadar();

    expect(screen.getByRole("alert")).toHaveTextContent("backend caído");
  });

  // Una señal caída puntúa igual que una sin datos: sin aviso el ranking parece sano.
  it.each<[string, Partial<ScoringSignals>, RegExp]>([
    ["una señal del score no aportó", { margen: "error" }, /Score incompleto.*sin predicción de baja/],
    ["el importe se normaliza contra todo el histórico", { percentiles_fuente: "global" }, /histórico completo/],
  ])("avisa cuando %s", (_caso, señales, aviso) => {
    radarState.data = { items: [tender()], signals: { ...SIGNALS_SANAS, ...señales } };
    renderRadar();

    expect(screen.getByRole("status")).toHaveTextContent(aviso);
  });

  it("junta todo lo que falló al puntuar en una sola banda, con el detalle a un clic", () => {
    const signals = { ...SIGNALS_SANAS, competencia: "error" as const, margen: "error" as const };
    radarState.data = { items: [tender()], signals };
    renderRadar();

    const banda = screen.getByRole("status");
    expect(banda).toHaveTextContent(/Score incompleto: sin histórico de competencia · sin predicción de baja\./);
    const detalle = screen.getByText(/sin histórico de competencia: esa dimensión puntúa neutra/);
    expect(detalle).not.toBeVisible();

    pulsar("Ver detalle");
    expect(detalle).toBeVisible();
    expect(within(banda).getByRole("button", { name: "Ocultar detalle" })).toHaveAttribute("aria-expanded", "true");
  });

  it("la fila dice la acción solo cuando es propia de esa señal", () => {
    radarState.data = {
      items: [
        tender({ titulo: "Con aviso", fecha_limite: diaISOEnDias(40), risk_flags: ["x"] }),
        tender({ id_externo: "LIC-2", titulo: "Cierra pronto", fecha_limite: diaISOEnDias(4) }),
      ],
      signals: SIGNALS_SANAS,
    };
    renderRadar();

    expect(screen.queryByText("Revisar los avisos")).not.toBeInTheDocument();
    expect(screen.getByText("Revisar disponibilidad")).toBeInTheDocument();
  });

  it("no avisa de nada cuando todas las señales están sanas", () => {
    renderRadar();

    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Completar mi perfil" })).not.toBeInTheDocument();
    // Sin métrica de calidad tampoco hay acierto que enseñar.
    expect(screen.queryByRole("button", { name: "Acierto del Radar" })).not.toBeInTheDocument();
  });

  // Qué pregunta y a quién, en `pedir-tecnologias.test.tsx`.
  it("sin perfil pide qué vende la empresa, y al guardarlo deja el foco en el Radar", async () => {
    radarState.data = { items: [tender()], signals: { ...SIGNALS_SANAS, afinidad_origen: "ninguno" } };
    renderRadar();
    fireEvent.click(await screen.findByRole("button", { name: "guardar lo que vende" }));
    expect(screen.getByRole("region", { name: "Radar" })).toHaveFocus();
  });

  it("en «Próximas», que no puntúa, no lo pide", async () => {
    radarState.data = { items: [tender()], signals: { ...SIGNALS_SANAS, afinidad_origen: "ninguno" } };
    renderRadar();
    const pedir = await screen.findByRole("button", { name: "guardar lo que vende" });
    pulsar(/^Próximas/);
    expect(pedir).not.toBeInTheDocument();
  });

  it("con el perfil caído no afirma que falte", async () => {
    const signals = { ...SIGNALS_SANAS, afinidad_origen: "ninguno" as const };
    radarState.data = { items: [tender()], signals };
    const { rerender } = renderRadar();
    const pedir = await screen.findByRole("button", { name: "guardar lo que vende" });
    radarState.data = { items: [tender()], signals: { ...signals, perfil: "error" } };
    rerender(<RadarView />);
    expect(pedir).not.toBeInTheDocument();
  });

  it("ofrece en el pie si la banda acierta", () => {
    const banda = { banda: "Caliente", ganadas: 8, resueltas: 12, precision: 8 / 12, suficiente: true };
    metricsState.data = { radar_quality: { minimo_por_banda: 10, bandas: [banda] } };
    renderRadar();
    pulsar("Acierto del Radar");

    expect(screen.getByText(/Precisión de la banda Caliente en tu organización/)).toBeInTheDocument();
    expect(screen.getByText("8/12")).toBeInTheDocument();
  });

  it("«Próximas» no inventa su contador y cambia de bandeja entera: ni score, ni orden, ni inspector", async () => {
    // La API doblada responde `{}`, sin `total`: «—» y no un «0» que afirmaría
    // que no hay compras anunciadas.
    renderRadar();
    expect(screen.getByRole("combobox", { name: "Orden" })).toBeInTheDocument();
    pulsar(/^Próximas\s*—$/);

    expect(screen.queryByText("Mantenimiento SAP")).not.toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: "Orden" })).not.toBeInTheDocument();
    expect(screen.queryByText(/Selecciona una señal/)).not.toBeInTheDocument();
    expect(await screen.findByText(/todavía\s+no han salido a licitación/)).toBeInTheDocument();
  });

  it("CU-61: «Subcontratas» no se pide hasta abrirla, y ocupa el sitio de la lista y del inspector", async () => {
    const pedidas = () => vi.mocked(apiGet).mock.calls.filter(([ruta]) => ruta === "/api/v1/radar/subcontratas");
    renderRadar();
    expect(pedidas()).toHaveLength(0);
    pulsar(/^Subcontratas\s*—$/);

    expect(await screen.findByText(/más de 300\.000 € que ha ganado otra empresa/)).toBeInTheDocument();
    expect(pedidas()).toHaveLength(1);
    expect(screen.getByText("0 contratos")).toBeInTheDocument();
    expect(screen.queryByText("Mantenimiento SAP")).not.toBeInTheDocument();
    expect(screen.queryByText(/Selecciona una señal/)).not.toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: "Orden" })).not.toBeInTheDocument();
  });

  it("dice que no hay fecha límite cuando el anuncio no la trae", async () => {
    conAnchoDePantalla(1366);
    renderRadar();

    expect(await screen.findByText(/Sin fecha límite publicada/)).toBeInTheDocument();
  });

  it("CU-10: contrasta solo la señal solicitada y distingue otros cierres de las tareas", async () => {
    conAnchoDePantalla(1366);
    radarState.data = {
      items: [
        tender({ fecha_limite: diaISOEnDias(8), explicacion: ["Encaja por CPV."], cpv: null }),
        tender({ id_externo: "LIC-2", titulo: "Otra señal" }),
      ],
    };
    renderRadar();
    const consultas = () => vi.mocked(fetchWithAuth).mock.calls.filter(([url]) => url.includes("/checklist"));
    expect(await screen.findByText("Encaja por CPV.")).toBeVisible();
    expect(consultas()).toHaveLength(0);
    pulsar("Contrastar capacidad y agenda");
    expect(await screen.findByText(/ISO caducada/, {}, { timeout: 5000 })).toBeVisible();
    expect(screen.getByRole("link", { name: /Completar los datos de capacidad/ })).toHaveAttribute(
      "href",
      "/equipo?tab=organizacion#capacidad",
    );
    expect(screen.getByText(/Por comprobar: Solvencia/)).toBeVisible();
    expect(screen.getByText(/si una UTE podría/)).toBeVisible();
    expect(screen.getByRole("link", { name: "Otra oferta" })).toHaveAttribute("href", "/oportunidades/2");
    expect(screen.queryByText(/La misma|Una tarea/)).not.toBeInTheDocument();
    pulsar("Seleccionar Otra señal");
    expect(screen.queryByText(/ISO caducada/)).not.toBeInTheDocument();
    expect(consultas()).toHaveLength(1);
  });
});

/** Tres señales, para distinguir la fila activa (la primera) de las demás. */
function montarTresFilas(ver?: string) {
  radarState.data = {
    items: ["uno", "dos", "tres"].map((n, i) => tender({ id_externo: `LIC-${i + 1}`, titulo: `Fila ${n}` })),
    signals: SIGNALS_SANAS,
  };
  return renderRadar(ver ? { ver } : {});
}
const renderTresFilas = (ver?: string) => montarTresFilas(ver).container;

/**
 * Abrir una oportunidad crea un pursuit y navega: una fila equivocada no se
 * deshace. El objeto de la acción tiene que ser el que se está mirando, y las
 * acciones ocultas no pueden ser paradas de tabulación.
 */
describe("RadarPage — foco y teclado", () => {
  const nombreFicha = /^Ver ficha de /;

  it("CU-10: Intro abre la ficha de la fila enfocada, no la seleccionada, sin crear la oportunidad del equipo", () => {
    const filas = renderTresFilas().querySelectorAll<HTMLElement>('[data-slot="radar-fila-seleccion"]');
    act(() => filas[2].focus());
    // Desde la fila propaga hasta `window`, donde escucha el atajo global.
    fireEvent.keyDown(filas[2], { key: "Enter" });

    expect(fichaEnUrl()).toBe("LIC-3");
    expect(createPursuit).not.toHaveBeenCalled();
    expect(push).not.toHaveBeenCalled();
  });

  it("Intro sin foco en ninguna fila abre la ficha de la seleccionada", () => {
    conAnchoDePantalla(1024);
    renderTresFilas();
    fireEvent.keyDown(document.body, { key: "j" });
    fireEvent.keyDown(document.body, { key: "Enter" });

    expect(fichaEnUrl()).toBe("LIC-2");
    expect(createPursuit).not.toHaveBeenCalled();
  });

  it("CU-10: J y K llevan el foco a la fila, e Intro abre esa y no la que se pulsó antes", () => {
    conAnchoDePantalla(1024);
    renderTresFilas();
    const fila = (nombre: string) => screen.getByRole("button", { name: `Seleccionar Fila ${nombre}` });
    const teclear = (key: string) => fireEvent.keyDown(document.activeElement!, { key });
    act(() => fila("uno").focus());
    teclear("j");
    teclear("j");
    expect(fila("tres")).toHaveFocus();
    // En el borde se queda en la última.
    teclear("j");
    expect(fila("tres")).toHaveFocus();
    teclear("k");
    teclear("Enter");

    expect(fila("dos")).toHaveFocus();
    expect(fichaEnUrl()).toBe("LIC-2");
  });

  it("con la ficha ya abierta al lado, Intro pasa el foco de la fila a la ficha", () => {
    conAnchoDePantalla(1280);
    renderTresFilas("LIC-1");
    // La monta el marco, no la pantalla (`ficha-flotante.tsx`).
    const ficha = document.body.appendChild(document.createElement("div"));
    ficha.dataset.slot = "ficha-flotante";
    ficha.tabIndex = -1;
    fireEvent.keyDown(document.body, { key: "j" });
    fireEvent.keyDown(document.activeElement!, { key: "Enter" });

    expect(ficha).toHaveFocus();
    ficha.remove();
  });

  it("al descartar con X la fila que tenía el foco, pasa a la que ocupa su sitio", async () => {
    conAnchoDePantalla(1024);
    renderTresFilas();
    fireEvent.keyDown(document.body, { key: "j" });
    fireEvent.keyDown(document.activeElement!, { key: "x" });

    await waitFor(() => expect(screen.getByRole("button", { name: "Seleccionar Fila tres" })).toHaveFocus());
    expect(screen.queryByRole("button", { name: "Seleccionar Fila dos" })).not.toBeInTheDocument();
  });

  it("en ficha móvil los atajos no actúan: no se ve sobre qué fila lo harían", () => {
    renderTresFilas();

    expect(fireEvent.keyDown(document.body, { key: "x" })).toBe(true);
    expect(fireEvent.keyDown(document.body, { key: "Enter" })).toBe(true);
    expect(fichaEnUrl()).toBeNull();
    expect(screen.getByRole("button", { name: "Descartar Fila uno" })).toBeInTheDocument();
  });

  // Si no, se lee un expediente mientras S y X actúan sobre otro.
  it.each([
    ["recorrer la lista", "j"],
    ["descartar la fila que se lee", "x"],
  ])("al %s, la ficha abierta pasa a la siguiente", async (_caso, key) => {
    conAnchoDePantalla(1024);
    renderTresFilas("LIC-1");
    fireEvent.keyDown(document.body, { key });

    await waitFor(() => expect(onUrlUpdate).toHaveBeenCalled());
    expect(onUrlUpdate.mock.lastCall?.[0].searchParams.get("ver")).toBe("LIC-2");
  });

  it("al cargar con la ficha de una fila abierta, esa es la activa", () => {
    expect(renderTresFilas("LIC-3").querySelector('[data-active="true"]')).toHaveTextContent("Fila tres");
  });

  it("si la fila sale de la lista sin tocarla, la ficha no cambia de expediente", async () => {
    // «Seguir» dentro de la ficha la saca de la bandeja: con la siguiente en su
    // sitio, «Abrir oportunidad» la creaba sobre un expediente que nadie pidió.
    const { container, rerender } = montarTresFilas("LIC-1");
    radarState.data = { ...radarState.data!, items: radarState.data!.items.slice(1) };
    rerender(<RadarView />);

    expect(container.querySelector('[data-active="true"]')).toHaveTextContent("Fila dos");
    // nuqs escribe la URL en diferido.
    await new Promise((resolver) => setTimeout(resolver, 100));
    expect(onUrlUpdate).not.toHaveBeenCalled();
  });

  it("anclada, la ficha ocupa el sitio del inspector", async () => {
    conAnchoDePantalla(1366);
    const { unmount } = montarTresFilas();
    expect(await screen.findByText("Desglose de score")).toBeInTheDocument();
    unmount();

    renderTresFilas("LIC-1");
    expect(screen.queryByText("Desglose de score")).not.toBeInTheDocument();
  });

  it.each([
    ["un botón de la página", "Solo elegibles"],
    ["un botón de la fila", "Descartar Fila uno"],
  ])("Intro sobre %s lo deja actuar y no abre además la ficha", (_caso, name) => {
    renderTresFilas();
    const boton = screen.getByRole("button", { name });
    act(() => boton.focus());
    const noCancelado = fireEvent.keyDown(boton, { key: "Enter" });

    expect(noCancelado).toBe(true);
    expect(fichaEnUrl()).toBeNull();
    expect(createPursuit).not.toHaveBeenCalled();
  });

  // Donde el inspector es un panel, «Ver ficha» lo abre y va aparte; anclado, abre
  // el expediente y ocupa el sitio de «Abrir», que ya está en el inspector.
  it.each([
    // En móvil la ficha la abre la propia fila: sus tres acciones son descartar, seguir y abrir.
    ["ficha móvil: las tres acciones de cada fila", 375, 3, 9],
    ["ficha con `Sheet`: esas y «Ver ficha»", 768, 3, 12],
    ["tabla: solo las cuatro de la fila activa", 1024, 3, 4],
    ["tabla con el inspector anclado: las tres de la fila activa", 1366, 3, 3],
  ])("acciones alcanzables con el teclado, %s (%i px)", (_caso, ancho, fichas, alcanzables) => {
    conAnchoDePantalla(ancho);
    const lista = renderTresFilas().querySelector('[data-slot="radar-lista"]')!;

    expect(screen.queryAllByRole("button", { name: nombreFicha })).toHaveLength(fichas);
    // El desglose del score y la capa de selección son paradas legítimas de cada fila.
    const acciones = Array.from(lista.querySelectorAll("button")).filter(
      (boton) =>
        !boton.closest("[inert]") &&
        boton.tabIndex !== -1 &&
        !["radar-score", "radar-fila-seleccion"].includes(boton.dataset.slot ?? ""),
    );
    expect(acciones).toHaveLength(alcanzables);
  });

  it.each([
    [1024, 1, "Fila dos"],
    [768, 2, "Fila tres"],
  ])("a %i px «Ver ficha» abre el inspector de su fila como panel", async (ancho, indice, titulo) => {
    conAnchoDePantalla(ancho);
    renderTresFilas();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.queryByText("Desglose de score")).not.toBeInTheDocument();

    fireEvent.click(screen.getAllByRole("button", { name: nombreFicha })[indice]);

    const panel = await screen.findByRole("dialog");
    await waitFor(() => expect(panel).toHaveTextContent(titulo));
    expect(panel).toHaveTextContent("Desglose de score");
  });

  it("al cerrar ese panel tras descartar en él, el foco va a la fila que queda activa", async () => {
    conAnchoDePantalla(1024);
    renderTresFilas();
    const abridor = screen.getAllByRole("button", { name: nombreFicha })[0];
    act(() => abridor.focus());
    fireEvent.click(abridor);
    const panel = await screen.findByRole("dialog");
    fireEvent.click(await within(panel).findByRole("button", { name: /^Descartar/ }));
    await waitFor(() => expect(panel).toHaveTextContent("Fila dos"));

    fireEvent.keyDown(panel, { key: "Escape" });
    await waitFor(() => expect(screen.getByRole("button", { name: "Seleccionar Fila dos" })).toHaveFocus());
  });

  it("en móvil tocar la fila abre la ficha del expediente, sin crear nada ni un icono aparte", () => {
    renderTresFilas();

    // Uno solo por fila, y es la capa: el nombre dice lo que hace el toque.
    const fila = screen.getByRole("button", { name: "Ver ficha de Fila dos" });
    expect(fila).toHaveAttribute("data-slot", "radar-fila-seleccion");
    expect(document.querySelector('[data-active][aria-current="true"]')).toBeNull();
    fireEvent.click(fila);

    expect(fichaEnUrl()).toBe("LIC-2");
    expect(createPursuit).not.toHaveBeenCalled();
  });
});

/**
 * jsdom no tiene layout: que no haya scroll horizontal y lo que mide un botón
 * se comprueba en `e2e/responsive.spec.ts`. Aquí se fija la forma, con las
 * clases de proxy.
 */
describe("RadarPage en móvil", () => {
  it("una señal es una fila y no dos árboles, y sus acciones solo se ocultan tras `lg:`", () => {
    const container = renderTresFilas();
    const acciones = container.querySelectorAll('[data-slot="radar-acciones"]');

    // Con una segunda lista para el móvil saldrían seis.
    expect(container.querySelectorAll("[data-active]")).toHaveLength(3);
    expect(acciones).toHaveLength(3);
    // Revelarlas al seleccionar convertiría descartar en dos toques.
    expect(acciones[1]).toHaveClass("lg:opacity-0", "lg:pointer-events-none");
    expect(acciones[1]).not.toHaveClass("opacity-0");
    expect(acciones[1]).not.toHaveClass("pointer-events-none");
  });

  it("los botones se dimensionan para el pulgar y la cabecera de columnas es solo de la tabla", () => {
    const { container } = renderRadar();

    // 36×36 en la base; los 26 px de la consola quedan tras `lg:`.
    for (const name of ["Descartar Mantenimiento SAP", "Seguir Mantenimiento SAP"]) {
      expect(screen.getByRole("button", { name })).toHaveClass("h-9", "w-9", "lg:h-6.5", "lg:w-6.5");
    }
    const abrir = screen.getByRole("button", { name: ABRIR });
    expect(abrir).toHaveClass("h-9", "lg:h-6.5");
    // En móvil se lee entero: la pista que lo aclara no existe en táctil.
    expect(abrir).toHaveTextContent("Abrir oportunidad");

    const cabecera = container.querySelector('[data-slot="radar-cabecera"]')!;
    expect(cabecera).toHaveClass("hidden", "lg:grid");
    expect(cabecera.className).not.toMatch(/(^|\s)grid-cols-/);
  });
});
