import { describe, it, expect, vi, beforeEach } from "vitest";
import { act, cleanup, render, screen, fireEvent, waitFor, within } from "@testing-library/react";
import type { PipelineAgenda } from "@/hooks/use-pursuits";

/**
 * La agenda renderiza lo que el backend ya fusionó y clasificó: dos carriles
 * sobre una misma cronología, tramos por urgencia, contadores y **una** acción
 * primaria por clase de compromiso. Esta suite fija que no recalcula nada, que
 * cada `kind` declara de qué clase es su fecha y que los gestos llaman a las
 * mutaciones correctas. Los hooks de datos se doblan uno a uno: no hay
 * QueryClientProvider.
 */

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));
vi.mock("@/hooks/use-calendario", () => ({
  useCalendarioEnlace: () => ({ data: { path: "/api/v1/exports/calendario.ics?u=1&t=k.s", eventos: 3 } }),
}));
// El visor tiene su propia suite; aquí importa qué expediente y qué cita recibe.
vi.mock("@/components/pliego/pagina-pliego-dialog", () => ({
  PaginaPliegoDialog: (props: { licitacionId: string; cita: { page_number: number }; onClose: () => void }) => (
    <div data-testid="pagina-pliego">
      {props.licitacionId} p. {props.cita.page_number}
      <button onClick={props.onClose}>Cerrar cita</button>
    </div>
  ),
}));

const {
  fijarFechaFin,
  toast,
  dismissMutate,
  createPursuit,
  updatePursuit,
  moverMutate,
  moverAsync,
  crearTarea,
  actualizarTarea,
  agendaArgs,
  agendaState,
  tasksState,
  filtersState,
  rol,
} = vi.hoisted(() => ({
  rol: { activo: "member" as string | undefined },
  fijarFechaFin: vi.fn(),
  toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn() }),
  dismissMutate: vi.fn((_vars?: unknown, opts?: { onSuccess?: () => void }) => opts?.onSuccess?.()),
  createPursuit: vi.fn().mockResolvedValue({ id: 42, organization_id: 3 }),
  updatePursuit: { mutate: vi.fn(), isPending: false, alAceptar: undefined as (() => void) | undefined },
  moverMutate: vi.fn(),
  // Retirar va con `mutateAsync`: son varias seguidas y hay que saber cuáles
  // salieron. Decidir es una sola y va con `mutate`.
  moverAsync: vi.fn(),
  crearTarea: vi.fn(),
  actualizarTarea: vi.fn(),
  agendaArgs: vi.fn(),
  agendaState: { data: undefined as unknown, isPending: false, error: null, refetch: vi.fn() },
  tasksState: { data: [] as unknown[], isPending: false, error: null },
  filtersState: { tecnologias: [] as string[], ccaas: [] as string[] },
}));

vi.mock("@/hooks/use-cartera", () => ({
  usePrepararRenovacion: () => ({ mutate: vi.fn(), isPending: false, error: null }),
  useFijarFechaFin: () => ({ mutate: fijarFechaFin, isPending: false }),
}));
vi.mock("@/lib/toast", () => ({ toast }));
vi.mock("@/hooks/use-organization", () => ({
  useRolActivo: () => rol.activo,
  usePuedeEscribir: () => rol.activo !== undefined && rol.activo !== "viewer",
  useActiveOrganizationId: () => 7,
  useOrganizationMembers: () => ({ data: [{ user_id: 5, display_name: "Ana", status: "active" }] }),
  useOrganizationStore: (selector: (s: unknown) => unknown) => selector({ setActiveOrganizationId: vi.fn() }),
}));
vi.mock("@/hooks/use-radar", () => ({
  useDismissRadarTender: () => ({ mutate: dismissMutate }),
  useRestoreRadarTender: () => ({ mutate: vi.fn() }),
}));
vi.mock("@/hooks/use-pursuits", async (original) => ({
  ...(await original<typeof import("@/hooks/use-pursuits")>()),
  usePipelineAgenda: (filtros: unknown) => {
    agendaArgs(filtros);
    return agendaState;
  },
  useCreatePursuit: () => ({ mutateAsync: createPursuit, isPending: false }),
  useUpdatePursuit: (_id: unknown, _meta: unknown, alAceptar?: () => void) =>
    Object.assign(updatePursuit, { alAceptar }),
  useMoverPursuit: () => ({ mutate: moverMutate, mutateAsync: moverAsync, isPending: false }),
}));
vi.mock("@/hooks/use-pursuit-tasks", () => ({
  usePursuitTasks: () => tasksState,
  useCrearTarea: () => ({ mutate: crearTarea, isPending: false }),
  useActualizarTarea: () => ({ mutate: actualizarTarea, isPending: false }),
  tareaAbierta: (t: { estado: string }) => t.estado === "pendiente" || t.estado === "en_curso",
}));
vi.mock("@/lib/filters", () => ({ useFilters: () => filtersState }));
vi.mock("@/lib/density", () => ({
  useDensity: (selector: (s: { compact: boolean }) => unknown) => selector({ compact: false }),
}));

import AgendaView from "../_components/agenda-view";
import { claveDe } from "../_components/agenda/agenda-meta";
import { irA, router } from "@/test/navegacion-superficial";

const { push } = router;

type AgendaItem = NonNullable<PipelineAgenda["items"]>[number];

function item(overrides: Partial<AgendaItem> = {}) {
  return {
    kind: "pursuit",
    urgencia: "semana",
    due_date: "2026-08-16",
    due_kind: "plazo",
    dias_restantes: 3,
    licitacion_id: "EXP-1",
    titulo: "Mantenimiento S/4",
    organo: "Junta de Andalucía",
    importe_eur: 940000,
    ccaa: "Andalucía",
    url: "https://contrataciondelestado.es/exp-1",
    pursuit_id: 11,
    status: "preparing",
    decision: "go",
    responsible_name: "Adri Speck",
    next_action: "Subir oferta",
    next_action_due: "2026-08-15",
    version: 2,
    ...overrides,
  } as AgendaItem;
}

const SIN_ACCION = { next_action: null, next_action_due: null };
const SIN_OPORTUNIDAD = { ...SIN_ACCION, status: null, decision: null, version: null };

const TAREA = item({
  kind: "tarea",
  urgencia: "hoy",
  due_kind: "accion",
  due_date: "2026-08-13",
  dias_restantes: 0,
  status: "qualifying",
  tarea_id: 77,
  tarea_texto: "Pedir el certificado de solvencia",
});

const CONTRATO_VENTANA = item({
  ...SIN_OPORTUNIDAD,
  kind: "contrato",
  urgencia: "mes",
  due_kind: "relicitacion",
  due_date: "2026-09-01",
  dias_restantes: 20,
  licitacion_id: "CON-1",
  titulo: "Soporte SAP SESCAM",
  organo: "SESCAM",
  pursuit_id: 90,
  cartera_id: 5,
  fecha_fin_efectiva: "2027-03-12",
  fecha_fin_origen: "duracion",
  relicitacion_preparar: "2026-09-01",
  relicitacion_desde: "2026-12-01",
  relicitacion_central: "2027-05-01",
  relicitacion_hasta: "2027-08-01",
  relicitacion_grupo: "una",
  relicitacion_n: 91,
  prorrogas_aplicadas: 1,
});

/** El mismo, con su nuevo concurso ya publicado y 45 días para presentarse. */
const CONTRATO_PUBLICADO = item({
  ...CONTRATO_VENTANA,
  urgencia: "despues",
  due_kind: "plazo",
  due_date: "2026-09-27",
  dias_restantes: 45,
  relicitacion_preparar: null,
  relicitacion_desde: null,
  relicitacion_central: null,
  relicitacion_hasta: null,
  relicitacion_grupo: null,
  relicitacion_n: null,
  relicitacion_licitacion_id: "CON-1-BIS",
  relicitacion_limite: "2026-09-27",
});

const CONTRATO_RENOVADO = item({
  ...SIN_OPORTUNIDAD,
  kind: "contrato",
  urgencia: "mes",
  due_kind: "fin_contrato",
  due_date: "2026-09-10",
  dias_restantes: 28,
  licitacion_id: "CON-2",
  titulo: "Mantenimiento BW AEAT",
  organo: "AEAT",
  pursuit_id: 91,
  cartera_id: 6,
  fecha_fin_efectiva: "2026-09-10",
  fecha_fin_origen: "publicada",
  renovacion_pursuit_id: 123,
  prorrogas_aplicadas: 0,
});

/** Contrato propio al que le quedan años: aún no toca preparar su nuevo concurso. */
const CONTRATO_LEJANO = item({
  ...CONTRATO_VENTANA,
  urgencia: "despues",
  due_date: "2028-03-12",
  dias_restantes: 577,
  licitacion_id: "CON-3",
  titulo: "Puesto de usuario de la Diputación",
  pursuit_id: 93,
  cartera_id: 7,
  fecha_fin_efectiva: "2028-09-12",
});

/** Contrato de la cartera cuya fuente no publicó ni fecha de fin ni duración. */
const CONTRATO_SIN_FIN = item({
  ...SIN_OPORTUNIDAD,
  kind: "contrato",
  urgencia: "sin_fecha",
  due_kind: "fin_contrato",
  due_date: null,
  dias_restantes: null,
  pursuit_id: 92,
  cartera_id: 8,
  fecha_fin_efectiva: null,
});

const SENAL = item({
  ...SIN_OPORTUNIDAD,
  kind: "senal",
  urgencia: "hoy",
  dias_restantes: 0,
  licitacion_id: "SEN-1",
  titulo: "Rollout SuccessFactors",
  pursuit_id: null,
  rule_nombre: "SAP RRHH",
});

/** Un plazo del pliego de la oportunidad 11, con su cita. */
function hito(datos: Partial<NonNullable<AgendaItem["hito"]>> = {}, overrides: Partial<AgendaItem> = {}): AgendaItem {
  return item({
    kind: "hito",
    due_kind: "hito_pliego",
    hito: {
      clave: "visita-1",
      tipo: "visita",
      nombre: "Visita",
      texto: "La visita será el 16 de agosto",
      origen_fecha: "leida",
      explicacion: null,
      cita: { documento_id: 4, page_number: 12, quote: "La visita será el 16 de agosto" },
      expediente_pliego: "EXP-ORIGINAL",
      ...datos,
    } as NonNullable<AgendaItem["hito"]>,
    ...overrides,
  });
}

/** Plazo de presentación pasado sin oferta: lo pendiente es cerrarla. */
const PASADO = item({
  ...SIN_ACCION,
  banda: "plazo_pasado",
  urgencia: "vencida",
  due_date: "2026-08-01",
  dias_restantes: -12,
  licitacion_id: "EXP-9",
  pursuit_id: 19,
  titulo: "Soporte Basis del SMS",
  status: "qualifying",
  decision: "pending",
  version: 4,
  cuenta_en: ["plazo_pasado"],
});

const PASADO_2 = item({
  ...PASADO,
  licitacion_id: "EXP-4",
  pursuit_id: 14,
  titulo: "Licencias SAP del Ayuntamiento",
  version: 2,
});

/** Sin plazo, pero sobre una licitación que ya se adjudicó a otros. */
const RESUELTA = item({
  ...PASADO,
  urgencia: "sin_fecha",
  due_date: null,
  dias_restantes: null,
  licitacion_id: "EXP-5",
  pursuit_id: 15,
  titulo: "Acuerdo marco de consultoría SAP",
  status: "identified",
  version: 6,
  expediente_estado: "RES",
  expediente_cerrado: true,
  adjudicatario: "Indra, Accenture",
});

const ADJUDICADA_A_INDRA = { expediente_cerrado: true, expediente_estado: "ADJ", adjudicatario: "Indra" };

/** Abierta desde Renovaciones sobre un contrato vivo de otro: se espera su relicitación. */
const ANTICIPADA = item({
  ...SIN_ACCION,
  ...ADJUDICADA_A_INDRA,
  urgencia: "mes",
  banda: "mes",
  due_kind: "relicitacion",
  due_date: "2026-08-01",
  dias_restantes: -12,
  licitacion_id: "EXP-8",
  pursuit_id: 20,
  titulo: "Servicio de CAU de la Diputación",
  status: "identified",
  decision: "pending",
  cuenta_en: ["sin_paso"],
  relicitacion_preparar: "2026-08-01",
  relicitacion_desde: "2026-11-01",
  relicitacion_central: "2027-03-01",
  relicitacion_hasta: "2027-07-01",
  relicitacion_grupo: "parcial",
  relicitacion_n: 35,
  fecha_fin_efectiva: "2027-02-01",
  fecha_fin_origen: "estimada_inicio",
});

/** Oferta entregada: el plazo ya no obliga, venza cuando venza. */
const PRESENTADA = item({
  banda: "en_resolucion",
  urgencia: "vencida",
  due_date: "2026-08-10",
  dias_restantes: -3,
  pursuit_id: 18,
  status: "submitted",
  next_action: null,
});

/** Oportunidad viva y ya decidida, sin tarea ni próxima acción. */
const SIN_PASO = item({
  ...SIN_ACCION,
  licitacion_id: "EXP-7",
  pursuit_id: 17,
  titulo: "Integraciones con la plataforma de contratación",
  cuenta_en: ["plazo_semana", "sin_paso"],
});

/** Oportunidad viva a la que le falta lo primero: decidir si se va. */
const SIN_DECIDIR = item({
  ...SIN_ACCION,
  licitacion_id: "EXP-6",
  pursuit_id: 16,
  titulo: "Migración a S/4HANA de la Diputación",
  status: "identified",
  decision: "pending",
  version: 3,
  cuenta_en: ["plazo_semana", "go_no_go", "sin_paso"],
});

const CONTADORES = {
  plazo_semana: 1,
  plazo_semana_importe_eur: 940000,
  accion_vencida: 1,
  go_no_go: 2,
  sin_paso: 0,
  plazo_pasado: 0,
};

function payload(overrides: Partial<PipelineAgenda> = {}) {
  return {
    organization_id: 3,
    items: [item(), TAREA, CONTRATO_VENTANA, CONTRATO_RENOVADO, SENAL],
    contadores: CONTADORES,
    reglas_activas: 1,
    pursuits_truncados: false,
    senales_truncadas: false,
    tareas_truncadas: false,
    ...overrides,
  };
}

/** Pinta la agenda con lo que manda la API; sin nada, con una fila de cada clase. */
function pintar(overrides: Partial<PipelineAgenda> = {}) {
  agendaState.data = payload(overrides);
  return render(<AgendaView />);
}

/**
 * Las filas y el inspector enseñan el mismo compromiso, así que las consultas
 * se acotan a uno de los dos: el título o el botón «Abrir oportunidad» existen en ambos.
 */
const filas = () => within(document.querySelector('[data-slot="agenda-filas"]') as HTMLElement);
const inspector = () => within(screen.getByRole("complementary", { name: "Detalle del compromiso" }));
const contador = (name: RegExp) =>
  within(screen.getByRole("group", { name: "Filtrar compromisos" })).getByRole("button", { name });

/** El botón en capa de una fila: en el navegador recibe el clic que cae en el título. */
function filaDe(titulo: string): HTMLElement {
  const escapado = titulo.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  return filas().getByRole("button", { name: new RegExp(`: ${escapado}`) });
}

type Zona = Pick<typeof screen, "getByRole" | "getByLabelText">;
const pulsar = (name: string | RegExp, zona: Zona = screen) => fireEvent.click(zona.getByRole("button", { name }));
const escribir = (campo: string, value: string, zona: Zona = screen) =>
  fireEvent.change(zona.getByLabelText(campo), { target: { value } });

/** Con el inspector al lado (`xl`) pulsar una fila la selecciona; en móvil, la abre. */
const matchMediaBase = window.matchMedia;
function conPantalla(ancho: "escritorio" | "movil") {
  window.matchMedia = (query) => ({
    ...matchMediaBase(query),
    matches: ancho === "escritorio" && query.includes("min-width"),
  });
}

beforeEach(() => {
  // El día desde el que están contados los `dias_restantes` de arriba.
  vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-08-13T09:00:00Z") });
  rol.activo = "member";
  conPantalla("escritorio");
  moverAsync.mockReset().mockResolvedValue({});
  updatePursuit.isPending = false;
  agendaState.isPending = false;
  tasksState.data = [];
  filtersState.tecnologias = [];
  filtersState.ccaas = [];
  // La lista; la vista por días, con la que se entra, está en `dias.test.tsx`.
  irA("/mi-pipeline?lista=1");
});

describe("AgendaView — sin inspector al lado", () => {
  beforeEach(() => conPantalla("movil"));

  it("tocar la fila va a donde vive el compromiso, también en las tareas y los plazos", () => {
    pintar({ items: [item(), { ...TAREA, pursuit_id: 12 }, hito(), CONTRATO_RENOVADO] });

    const destino = (nombre: RegExp) => {
      pulsar(nombre, filas());
      return push.mock.lastCall?.[0];
    };
    expect(destino(/^Oportunidad: /)).toBe("/oportunidades/11");
    expect(destino(/^Tarea: /)).toBe("/oportunidades/12");
    expect(destino(/^Plazo del pliego: /)).toBe(`/oportunidades/${hito().pursuit_id}`);
    expect(destino(/^Contrato: /)).toBe("/oportunidades/123");
    expect(actualizarTarea).not.toHaveBeenCalled();
    expect(document.querySelector('[data-slot="agenda-filas"] [data-active]')).toBeNull();
  });

  it("tocar una señal o una renovación la lee: no crea la oportunidad ni con dos toques", () => {
    const renovacion = item({ kind: "renovacion", licitacion_id: "REN-1", titulo: "Vence pronto", pursuit_id: null });
    const { unmount } = pintar({ items: [renovacion, SENAL] });
    const ficha = () => new URLSearchParams(window.location.search).get("ver");

    const fila = filaDe("Vence pronto");
    fireEvent.click(fila);
    fireEvent.dblClick(fila);
    fireEvent.keyDown(fila, { key: "Enter" });
    expect(ficha()).toBe("REN-1");
    unmount();

    irA("/mi-pipeline?carril=triaje");
    pintar({ items: [renovacion, SENAL] });
    pulsar(/^Señal: /, filas());
    expect(ficha()).toBe(SENAL.licitacion_id);
    expect(createPursuit).not.toHaveBeenCalled();
    expect(push).not.toHaveBeenCalled();
  });

  it("«Editar acción» lleva a la ficha: el editor del inspector no se ve", () => {
    pintar({ items: [{ ...TAREA, tarea_id: null }] });

    pulsar("Editar acción", filas());
    expect(push).toHaveBeenCalledWith("/oportunidades/11");
  });
});

describe("AgendaView — carriles", () => {
  it("separa compromisos de señales sin triar, y cambiar de carril va a la URL sin navegar", () => {
    const entradas = window.history.length;
    pintar();

    const tabs = within(screen.getByRole("tablist", { name: "Carriles de la agenda" }));
    const compromisos = tabs.getByRole("tab", { name: /Compromisos/ });
    const triaje = tabs.getByRole("tab", { name: /Por triar/ });
    expect(compromisos).toHaveAttribute("aria-selected", "true");
    expect(within(compromisos).getByText("4")).toBeInTheDocument();
    expect(triaje).toHaveTextContent("1");
    expect(screen.queryByText("Rollout SuccessFactors")).toBeNull();

    fireEvent.click(triaje);

    // Ni `replace` ni `push` del router: cambiar de carril no pide nada al
    // servidor, y no deja una entrada de historial más.
    expect(router.replace).not.toHaveBeenCalled();
    expect(push).not.toHaveBeenCalled();
    expect(window.location.search).toBe("?lista=1&carril=triaje");
    expect(window.history.length).toBe(entradas);
    expect(triaje).toHaveAttribute("aria-selected", "true");
    expect(filas().getByText("Rollout SuccessFactors")).toBeInTheDocument();
  });

  it("con `?carril=triaje` enseña las señales, con la regla que las trajo, y no los compromisos", () => {
    irA("/mi-pipeline?carril=triaje");
    pintar();

    expect(filas().getByText("Rollout SuccessFactors")).toBeInTheDocument();
    expect(filas().queryByText("Mantenimiento S/4")).toBeNull();
    expect(screen.getByText("Plazo de presentación · Regla «SAP RRHH» · Junta de Andalucía")).toBeInTheDocument();
    expect(inspector().getByText(/Por qué está en la bandeja/)).toBeInTheDocument();
    expect(inspector().getByText("«SAP RRHH»")).toBeInTheDocument();
  });

  it("`solo_mios` va a la URL sin navegar y la consulta sale ya filtrada", () => {
    pintar();
    expect(agendaArgs).toHaveBeenLastCalledWith(expect.objectContaining({ soloMios: false }));

    pulsar("Solo míos");

    expect(window.location.search).toBe("?lista=1&mios=1");
    expect(router.replace).not.toHaveBeenCalled();
    expect(agendaArgs).toHaveBeenLastCalledWith(expect.objectContaining({ soloMios: true }));
  });

  it("entrar con `?mios=1` pide solo lo mío, con TODAS las tecnologías y CCAA del ámbito", () => {
    irA("/mi-pipeline?mios=1");
    filtersState.tecnologias = ["SAP", "Oracle"];
    filtersState.ccaas = ["MD", "AN"];
    pintar();

    expect(agendaArgs).toHaveBeenCalledWith({ soloMios: true, tecnologia: "SAP,Oracle", ccaa: "MD,AN" });
  });

  it("sin reglas activas no hay bandeja: dice cómo llenarla y `?carril=triaje` cae en los compromisos", () => {
    irA("/mi-pipeline?lista=1&carril=triaje");
    pintar({ items: [item()], reglas_activas: 0 });

    expect(screen.queryByRole("tablist", { name: "Carriles de la agenda" })).toBeNull();
    expect(screen.getByRole("link", { name: /Crea tu primera regla/ })).toHaveAttribute("href", "/mi-watchlist");
    expect(filas().getByText("Mantenimiento S/4")).toBeInTheDocument();
  });

  it("con una API que no manda contadores ni reglas, no inventa ceros y el carril sigue ahí", () => {
    pintar({ contadores: undefined, reglas_activas: undefined });

    expect(screen.queryByRole("group", { name: "Filtrar compromisos" })).toBeNull();
    expect(screen.getByRole("tablist", { name: "Carriles de la agenda" })).toBeInTheDocument();
  });

  it("mientras carga no enseña ceros en las pestañas", () => {
    agendaState.data = undefined;
    agendaState.isPending = true;
    render(<AgendaView />);

    expect(screen.getByRole("tab", { name: /Compromisos/ })).toHaveTextContent(/^Compromisos$/);
  });

  it("sin compromisos lo dice y lleva al Radar", () => {
    pintar({ items: [] });

    expect(screen.getByText("Sin compromisos por delante")).toBeInTheDocument();
    pulsar(/Abrir el Radar/);
    expect(push).toHaveBeenCalledWith("/radar");
  });

  it("el recorte de tareas se declara", () => {
    pintar({ tareas_truncadas: true });
    expect(screen.getByRole("status")).toHaveTextContent(/hay más tareas que las listadas/);
  });
});

describe("AgendaView — una fila por clase de compromiso", () => {
  it("cada `kind` declara de qué clase es su fecha, y qué día cae", () => {
    const lejos = item({ urgencia: "despues", pursuit_id: 12, due_date: "2027-01-31", dias_restantes: 171 });
    pintar({ items: [item(), TAREA, CONTRATO_VENTANA, CONTRATO_RENOVADO, { ...lejos, organo: "AENA" }] });

    for (const tramo of [/Hoy · 1/, /Próximos 7 días · 1/, /Próximos 30 días · 2/, /Más adelante · 1/]) {
      expect(screen.getByText(tramo)).toBeInTheDocument();
    }
    // Oportunidad: plazo externo, estado y responsable.
    expect(
      screen.getByText("Plazo de presentación · Preparando oferta · Adri Speck · Junta de Andalucía"),
    ).toBeInTheDocument();
    // Tarea: el título es lo que hay que hacer, y la meta dice de quién y de qué es.
    expect(screen.getByText("Pedir el certificado de solvencia")).toBeInTheDocument();
    expect(screen.getByText("Acción · Junta de Andalucía · En cualificación · Mantenimiento S/4")).toBeInTheDocument();
    // Contrato por renovar: el chip es cuándo prepararse, y la línea dice cuándo
    // se espera el nuevo concurso y cuándo acaba el contrato — tres fechas.
    expect(
      screen.getByText(
        "Preparar el nuevo concurso · SESCAM · se espera hacia may 2027 · fin del contrato, 12 mar 2027",
      ),
    ).toBeInTheDocument();
    // Contrato ya renovado: la fecha es el fin efectivo, con su origen.
    expect(screen.getByText("Fin de contrato · AEAT · fecha publicada")).toBeInTheDocument();

    // «3 d» solo no dice que cae en domingo; a más de un mes vista, el año.
    expect(filas().getByText("dom 16 ago")).toBeInTheDocument();
    expect(filas().getByText("3 d")).toBeInTheDocument();
    expect(filas().getByText("31 ene 2027")).toBeInTheDocument();
  });

  it("la fórmula administrativa del título se salta en la tarea y se atenúa en la señal", () => {
    const titulo = "El objeto del presente contrato es la contratación de los servicios de migración a S/4HANA";
    pintar({ items: [{ ...TAREA, titulo }] });
    expect(
      filas().getByRole("button", { name: /: Pedir.*En cualificación · servicios de migración a S\/4HANA/ }),
    ).toBeInTheDocument();
    cleanup();

    irA("/mi-pipeline?carril=triaje");
    pintar({ items: [{ ...SENAL, titulo }] });
    expect(filas().getByText(/^El objeto del presente contrato/)).toHaveClass("text-muted-foreground");
  });

  it("ofrece una sola acción primaria por clase", () => {
    pintar();

    expect(filas().getByRole("button", { name: /^Abrir ficha/ })).toBeInTheDocument();
    expect(filas().getByRole("button", { name: /Preparar renovación/ })).toBeInTheDocument();
    pulsar("Completar", filas());
    expect(actualizarTarea).toHaveBeenCalledWith({ pursuitId: 11, taskId: 77, estado: "hecha" }, expect.anything());
    // El contrato que ya tiene renovación enlaza a ella, no a sí mismo.
    pulsar("Ver renovación", filas());
    expect(push).toHaveBeenCalledWith("/oportunidades/123");
  });

  it("solo lleva énfasis la acción de lo que urge o de la fila activa", () => {
    const tarea = (id: number, urgencia: AgendaItem["urgencia"]) =>
      item({ ...TAREA, urgencia, tarea_id: id, tarea_texto: `Tarea ${id}` });
    pintar({ items: [tarea(1, "vencida"), tarea(2, "hoy"), tarea(3, "mes")] });

    const [vencida, hoy, mes] = filas().getAllByRole("button", { name: "Completar" });
    expect(vencida).toHaveClass("text-primary");
    expect(hoy).toHaveClass("text-primary");
    expect(mes).not.toHaveClass("text-primary");

    pulsar(/^Tarea: Tarea 3/, filas());
    expect(mes).toHaveClass("text-primary");
  });

  it("el doble clic abre la fila, pero no cuando cae en uno de sus botones", () => {
    pintar();

    fireEvent.dblClick(filas().getByRole("button", { name: "Completar" }));
    expect(push).not.toHaveBeenCalled();

    fireEvent.dblClick(filaDe("Mantenimiento BW AEAT"));
    expect(push).toHaveBeenCalledWith("/oportunidades/123");
  });

  it("una señal se abre como oportunidad, se descarta con deshacer, se pospone o se revisa en el Radar", async () => {
    irA("/mi-pipeline?carril=triaje");
    pintar();
    expect(screen.getByRole("link", { name: "Revisarlas en el Radar" })).toHaveAttribute("href", "/radar?alertas=1");

    pulsar("Descartar señal", filas());
    // La agenda descarta sin el score delante: no manda uno inventado.
    expect(dismissMutate).toHaveBeenLastCalledWith({ idExterno: "SEN-1" }, expect.any(Object));
    expect(toast).toHaveBeenCalledWith(
      "Señal descartada",
      expect.objectContaining({ action: expect.objectContaining({ label: "Deshacer" }) }),
    );

    pulsar(/Posponer/, inspector());
    expect(dismissMutate).toHaveBeenLastCalledWith(
      { idExterno: "SEN-1", accion: "posponer", dias: 7 },
      expect.any(Object),
    );

    pulsar("Abrir oportunidad", filas());
    await waitFor(() => expect(push).toHaveBeenCalledWith("/oportunidades/42"));
    expect(createPursuit).toHaveBeenCalledWith({ licitacion_id: "SEN-1" });
  });

  it.each<[string, Partial<AgendaItem>, string]>([
    [
      "con hora publicada, la dice",
      { due_hora: "14:00" },
      "Plazo de presentación a las 14:00 · Preparando oferta · Adri Speck · Junta de Andalucía",
    ],
    [
      "si vence hoy, la hora va en el propio aviso",
      { urgencia: "hoy", banda: "hoy", dias_restantes: 0, due_hora: "09:00" },
      "hoy 09:00",
    ],
    [
      "si venció hoy, no lo anuncia como un plazo todavía abierto",
      { urgencia: "vencida", banda: "plazo_pasado", dias_restantes: 0, due_hora: "09:00" },
      "venció hoy",
    ],
    [
      "el estado de decisión se dice entero",
      { status: "go_no_go", decision: "pending" },
      "Plazo de presentación · Pendiente de Go/No-Go · Adri Speck · Junta de Andalucía",
    ],
  ])("%s", (_caso, overrides, texto) => {
    pintar({ items: [item(overrides)] });
    expect(filas().getByText(texto)).toBeInTheDocument();
  });

  it("si ya toca preparar el nuevo concurso no se cuenta como retraso", () => {
    pintar({ items: [{ ...CONTRATO_VENTANA, urgencia: "vencida", dias_restantes: -12 }] });

    expect(filas().getByText("toca ya")).toBeInTheDocument();
    expect(filas().queryByText("−12 d")).toBeNull();
    expect(filas().getByText(/^Preparar el nuevo concurso · SESCAM · se espera hacia/)).toBeInTheDocument();
  });

  it("con el nuevo concurso ya publicado manda su plazo, y la renovación sale con su expediente puesto", () => {
    pintar({ items: [CONTRATO_PUBLICADO] });

    expect(filas().getByText("Plazo del nuevo concurso · SESCAM · fin del contrato, 12 mar 2027")).toBeInTheDocument();
    expect(filas().getByText("45 d")).toBeInTheDocument();
    expect(inspector().getByText("Ya ha salido: ver el concurso")).toBeInTheDocument();
    expect(inspector().getByText("último día para presentarse, 27 sept 2026")).toBeInTheDocument();
    pulsar("Preparar renovación", filas());
    expect(screen.getByLabelText("Expediente de la relicitación")).toHaveValue("CON-1-BIS");
  });

  it("sin la base sin IVA enseña el importe publicado, y el detalle dice que es ese", () => {
    pintar({ items: [item({ importe_eur: null, importe_publicado: 250_000 })] });
    expect(filas().getByText("250 mil €")).toBeInTheDocument();
    const detalle = within(screen.getByRole("complementary", { name: "Detalle del compromiso" }));
    expect(detalle.getByText("Importe publicado").nextSibling).toHaveTextContent("250 mil €");
  });

  it("la tarea que va detrás de su oportunidad no repite de quién es ni su importe", () => {
    const suya = { ...TAREA, urgencia: "semana", dias_restantes: 2 } as const;
    pintar({ items: [item({ tareas_abiertas: 1 }), suya] });

    expect(filas().getByText("Acción de esta oportunidad")).toBeInTheDocument();
    expect(filas().getAllByText("940 mil €")).toHaveLength(1);
    expect(
      filas().getByText(
        "Plazo de presentación · Preparando oferta · 1 tarea abierta · Adri Speck · Junta de Andalucía",
      ),
    ).toBeInTheDocument();
  });
});

describe("AgendaView — plazos del pliego", () => {
  it("distingue el plazo leído, el calculado y el que no tiene fecha", () => {
    const calculada = "Calculada: 6 días naturales antes del fin del plazo de presentación (22/08/2026).";
    pintar({
      items: [
        item(),
        hito(),
        hito({ clave: "consultas-1", nombre: "Fin de consultas", origen_fecha: "calculada", explicacion: calculada }),
        hito(
          { clave: "muestras-1", nombre: "Muestras", texto: "En el lugar que se indique", origen_fecha: null },
          { due_date: null, dias_restantes: null, urgencia: "sin_fecha", banda: "semana" },
        ),
      ],
    });
    // El nombre entero: el botón de abrir la ficha también lleva el del plazo.
    const fila = (nombre: string) => within(filaDe(`${nombre}. `).parentElement as HTMLElement);

    expect(fila("Visita").getByText("Fecha escrita en el pliego")).toBeInTheDocument();
    expect(fila("Visita").getByText("3 d")).not.toHaveClass("border-dashed");

    expect(fila("Fin de consultas").getByText(calculada)).toBeInTheDocument();
    expect(fila("Fin de consultas").getByText("3 d")).toHaveClass("border-dashed");

    // Sin fecha: lo que dice el pliego y ningún color de urgencia, aunque vaya
    // en el tramo de su oportunidad.
    expect(fila("Muestras").getByText("El pliego dice «En el lugar que se indique»")).toBeInTheDocument();
    expect(fila("Muestras").getByText("sin fecha")).not.toHaveClass("text-warning");
  });

  it("dos lotes del mismo expediente comparten el plazo sin confundirse", () => {
    // El pliego es uno: los dos hitos traen el mismo expediente y la misma clave.
    const lotes = [hito(), hito({}, { pursuit_id: 12, titulo: "Mantenimiento S/4 · Lote 2" })];
    expect(new Set(lotes.map(claveDe)).size).toBe(2);
  });

  it("suelto en su tramo dice de qué oportunidad es, y lleva a la cita del pliego que se leyó", () => {
    pintar({ items: [hito()] });

    expect(screen.getByText("Mantenimiento S/4 · Fecha escrita en el pliego")).toBeInTheDocument();
    expect(inspector().getByText("«La visita será el 16 de agosto»")).toBeInTheDocument();
    expect(inspector().getByText(/Página 12/)).toBeInTheDocument();

    pulsar("Ver en el pliego", filas());
    // El expediente de la ficha, no el de la oportunidad: una republicación lee
    // el pliego del anuncio original.
    expect(screen.getByTestId("pagina-pliego")).toHaveTextContent("EXP-ORIGINAL p. 12");
    pulsar("Cerrar cita");
    expect(screen.queryByTestId("pagina-pliego")).not.toBeInTheDocument();
  });

  it("sin cita no la ofrece: lleva a la ficha de la oportunidad", () => {
    pintar({ items: [hito({ cita: null })] });

    expect(screen.queryByRole("button", { name: "Ver en el pliego" })).not.toBeInTheDocument();
    pulsar("Abrir ficha", filas());
    expect(push).toHaveBeenCalledWith("/oportunidades/11");
  });

  it("el de recurrir (CU-57) es un plazo legal: no cita el pliego y lleva a la oportunidad", () => {
    const explicacion = "15 días hábiles desde la adjudicación publicada (07/01/2027). Es una estimación.";
    const recurso = {
      clave: "recurso_adjudicacion",
      tipo: "recurso",
      nombre: "Fin del plazo para recurrir",
      texto: "Recurso especial en materia de contratación",
      origen_fecha: "calculada",
      explicacion,
      cita: null,
    } as const;
    pintar({ items: [hito(recurso, { due_kind: "plazo_legal" })] });

    expect(filas().getByRole("button", { name: /^Plazo legal: Fin del plazo para recurrir/ })).toBeInTheDocument();
    expect(inspector().getByText("Recurso especial en materia de contratación")).toBeInTheDocument();
    expect(inspector().getByText(explicacion)).toBeInTheDocument();
    expect(inspector().queryByText("Lo que dice el pliego")).not.toBeInTheDocument();
    pulsar("Abrir ficha", filas());
    expect(push).toHaveBeenCalledWith("/oportunidades/11");
  });
});

it("AgendaView — la revisión de un contrato ganado (CU-49) se registra: completarla aquí la perdería", () => {
  pintar({ items: [{ ...TAREA, status: "won", titulo: "Soporte SAP SESCAM" }] });
  const destino = "/oportunidades?vista=cartera&obligaciones=11";

  expect(filas().getByText("Obligación del contrato · Junta de Andalucía · Soporte SAP SESCAM")).toBeInTheDocument();
  expect(filas().queryByRole("button", { name: /Completar/ })).not.toBeInTheDocument();
  pulsar(/Registrar revisión/, filas());
  expect(push).toHaveBeenLastCalledWith(destino);

  // `C` tampoco la da por hecha, y el atajo no se anuncia.
  expect(screen.queryByText("completar tarea")).not.toBeInTheDocument();
  push.mockClear();
  fireEvent.keyDown(window, { key: "c" });
  expect(actualizarTarea).not.toHaveBeenCalled();
  expect(push).toHaveBeenCalledWith(destino);
});

describe("AgendaView — inspector", () => {
  it("primero lo que se hace; después la fecha externa, la interna y las tareas reales", () => {
    tasksState.data = [
      { id: 77, titulo: "Pedir el certificado de solvencia", vence: "2026-08-13", estado: "pendiente" },
      { id: 78, titulo: "Revisar el PPT", vence: null, estado: "hecha" },
    ];
    pintar();

    const texto = screen.getByRole("complementary", { name: "Detalle del compromiso" }).textContent ?? "";
    expect(texto.indexOf("Abrir ficha")).toBeGreaterThan(-1);
    expect(texto.indexOf("Abrir ficha")).toBeLessThan(texto.indexOf("Fechas"));
    for (const rotulo of ["Fechas", "Presentación", "Externo", "Próxima acción", "Interna", "Tareas"]) {
      expect(inspector().getByText(rotulo)).toBeInTheDocument();
    }
    // Un solo formulario: el de tareas.
    expect(inspector().queryByLabelText("Editar la próxima acción a mano")).toBeNull();

    const casillas = inspector().getAllByRole("checkbox");
    expect(casillas.map((casilla) => casilla.getAttribute("aria-checked"))).toEqual(["false", "true"]);
    fireEvent.click(casillas[0]);
    expect(actualizarTarea).toHaveBeenCalledWith({ pursuitId: 11, taskId: 77, estado: "hecha" });
  });

  it("una tarea enseña el plazo de su oportunidad aunque el filtro la deje fuera, y sin ella no dice nada", () => {
    irA("/mi-pipeline?lista=1&filtro=accion_vencida");
    const tarea = { ...TAREA, cuenta_en: ["accion_vencida" as const] };
    pintar({ items: [item(), tarea] });
    const linea = inspector().getByText("Presentación").closest("div")!;
    expect(linea).toHaveTextContent(/3 d\s*16 ago 2026/);
    // El tono de la Agenda: la semana, en ámbar.
    expect(within(linea).getByText("3 d")).toHaveClass("text-warning");
    cleanup();

    pintar({ items: [tarea] });
    expect(inspector().queryByText("Presentación")).toBeNull();
    expect(inspector().getByText("Interna")).toBeInTheDocument();
  });

  it("añade una tarea con su fecha", () => {
    pintar();
    escribir("Nueva tarea", "  Llamar al órgano  ", inspector());
    escribir("Fecha de la nueva tarea", "2026-08-20", inspector());
    pulsar("Añadir", inspector());

    expect(crearTarea).toHaveBeenCalledWith(
      { pursuitId: 11, titulo: "Llamar al órgano", vence: "2026-08-20" },
      expect.anything(),
    );
  });

  it("asigna responsable, esfuerzo y una tarea previa al crear la siguiente", () => {
    tasksState.data = [{ id: 77, titulo: "Calcular margen", estado: "pendiente" }];
    pintar();
    const panel = inspector();
    escribir("Nueva tarea", "Revisar", panel);
    fireEvent.click(panel.getByText("Responsable, horas y dependencias"));
    escribir("Horas estimadas", "2.5", panel);
    escribir("Responsable de la tarea", "5", panel);
    fireEvent.click(within(panel.getByRole("group", { name: "Depende de" })).getByRole("checkbox"));
    pulsar("Añadir", panel);

    expect(crearTarea).toHaveBeenCalledWith(
      expect.objectContaining({ responsable_user_id: 5, horas_estimadas: 2.5, dependencias: [77] }),
      expect.anything(),
    );
  });

  it("el contrato enseña fin efectivo, prórrogas, nuevo concurso y sus dos enlaces, y deja corregir su fecha", () => {
    pintar();
    fireEvent.click(filaDe("Mantenimiento BW AEAT"));

    for (const rotulo of ["Fin efectivo", "Prórrogas aplicadas", "Nuevo concurso"]) {
      expect(inspector().getByText(rotulo)).toBeInTheDocument();
    }
    expect(inspector().getByText(/alertas de este contrato salen a 6, 3 y 1 mes/)).toBeInTheDocument();
    const enlace = (name: string) => inspector().getByRole("link", { name });
    expect(enlace("Oportunidad ganada")).toHaveAttribute("href", "/oportunidades/91");
    expect(enlace("Renovación preparada")).toHaveAttribute("href", "/oportunidades/123");

    fireEvent.click(filaDe("Soporte SAP SESCAM"));
    // La estimación va con su margen y con los casos en los que se apoya.
    expect(inspector().getByText("se espera hacia may 2027")).toBeInTheDocument();
    expect(inspector().getByText("entre dic 2026 y ago 2027")).toBeInTheDocument();
    expect(inspector().getByText(/Admite prórroga\. De 91 contratos parecidos que volvieron a salir/)).toBeVisible();
    pulsar("Cambiar la fecha de fin", inspector());
    // Parte de la fecha que hay: corregir un día no obliga a teclearla entera.
    expect(screen.getByLabelText("Fecha de fin del contrato")).toHaveValue("2027-03-12");
  });
});

describe("AgendaView — teclado", () => {
  it("`C` completa la tarea activa, y sobre otra cosa no hace nada", () => {
    pintar();
    expect(screen.getByText("completar tarea")).toBeInTheDocument();

    fireEvent.keyDown(window, { key: "c" });
    expect(actualizarTarea).not.toHaveBeenCalled();

    // J baja a la tarea (segunda fila del carril de compromisos).
    fireEvent.keyDown(window, { key: "j" });
    fireEvent.keyDown(window, { key: "c" });
    expect(actualizarTarea).toHaveBeenCalledWith({ pursuitId: 11, taskId: 77, estado: "hecha" }, expect.anything());
  });

  it("en ficha móvil los atajos no actúan: no se ve qué fila está seleccionada", () => {
    conPantalla("movil");
    pintar();

    fireEvent.keyDown(window, { key: "j" });
    fireEvent.keyDown(window, { key: "c" });
    expect(actualizarTarea).not.toHaveBeenCalled();
  });

  it("⏎ abre la fila activa; con el foco en un botón o en otra fila, manda el foco", () => {
    pintar();

    // El atajo escucha en `window`: sin esta salvedad, ⏎ en «Solo míos» abría
    // la ficha de la fila seleccionada.
    fireEvent.keyDown(screen.getByRole("button", { name: "Solo míos" }), { key: "Enter" });
    expect(push).not.toHaveBeenCalled();

    // La activa sigue siendo la primera (oportunidad 11); el foco está en el contrato.
    fireEvent.keyDown(filas().getByRole("button", { name: /^Contrato: Mantenimiento BW AEAT/ }), { key: "Enter" });
    expect(push.mock.calls).toEqual([["/oportunidades/123"]]);
  });

  it("⏎ sin foco en nada abre la primera", () => {
    pintar();
    fireEvent.keyDown(window, { key: "Enter" });
    expect(push).toHaveBeenCalledWith("/oportunidades/11");
  });

  it("solo anuncia los atajos que hacen algo en lo que hay delante", () => {
    // Compromisos sin ninguna tarea: ni abrir oportunidad, ni descartar, ni completar.
    const { unmount } = pintar({ items: [item(), SENAL] });
    for (const atajo of ["navegar", "abrir"]) expect(screen.getByText(atajo)).toBeInTheDocument();
    for (const atajo of ["abrir oportunidad", "descartar", "completar tarea"])
      expect(screen.queryByText(atajo)).toBeNull();
    unmount();

    irA("/mi-pipeline?carril=triaje");
    pintar();
    for (const atajo of ["abrir oportunidad", "descartar"]) expect(screen.getByText(atajo)).toBeInTheDocument();
    expect(screen.queryByText("completar tarea")).toBeNull();
  });
});

describe("AgendaView — contadores que filtran", () => {
  it("pinta los que tienen algo, con el número que manda la API", () => {
    pintar();

    // Lo que está en juego es lo que todavía se puede presentar.
    expect(contador(/^1 por presentar en 7 días/)).toHaveTextContent("940 mil €");
    expect(contador(/^1 acción vencida o de hoy$/)).toBeInTheDocument();
    expect(contador(/^2 por decidir$/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /sin próxima acción/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /por cerrar/ })).toBeNull();
  });

  it("un contador a cero solo sale si está encendido, para poder apagarlo", () => {
    irA("/mi-pipeline?lista=1&filtro=plazo_pasado");
    pintar();

    fireEvent.click(contador(/^0 por cerrar$/));
    expect(screen.queryByRole("button", { name: /por cerrar/ })).toBeNull();
  });

  it("sin importes publicados no dice «0 €»", () => {
    pintar({ contadores: { ...CONTADORES, plazo_semana_importe_eur: 0 } });

    expect(contador(/por presentar en 7 días/)).not.toHaveTextContent("€");
  });

  it("pulsar uno deja solo sus filas y lo escribe en la URL sin navegar", () => {
    pintar({ items: [item(), SIN_PASO, TAREA], contadores: { ...CONTADORES, sin_paso: 1 } });

    const chip = contador(/sin próxima acción/);
    expect(chip).toHaveAttribute("aria-pressed", "false");
    fireEvent.click(chip);

    expect(window.location.search).toBe("?lista=1&filtro=sin_paso");
    expect(router.replace).not.toHaveBeenCalled();
    expect(chip).toHaveAttribute("aria-pressed", "true");
    // Las filas son las que la API marcó: aquí no se vuelve a decidir nada.
    expect(filas().getByText("Integraciones con la plataforma de contratación")).toBeInTheDocument();
    expect(filas().queryByText("Mantenimiento S/4")).toBeNull();
    expect(filas().queryByText("Pedir el certificado de solvencia")).toBeNull();

    fireEvent.click(chip);
    expect(window.location.search).toBe("?lista=1");
    expect(filas().getByText("Mantenimiento S/4")).toBeInTheDocument();
  });

  it("si el filtro del enlace se queda sin filas, lo dice y deja quitarlo", () => {
    irA("/mi-pipeline?lista=1&filtro=plazo_pasado");
    pintar({ items: [item()] });

    expect(screen.queryByText("Sin compromisos por delante")).toBeNull();
    expect(screen.getByText("Nada en «por cerrar»")).toBeInTheDocument();

    pulsar("Quitar el filtro");
    expect(window.location.search).toBe("?lista=1");
    expect(filas().getByText("Mantenimiento S/4")).toBeInTheDocument();
  });

  it("desde «Por triar», filtrar vuelve a los compromisos sin salir de la lista", () => {
    irA("/mi-pipeline?carril=triaje");
    pintar();

    fireEvent.click(contador(/por decidir/));

    expect(window.location.search).toBe("?filtro=go_no_go&lista=1");
    expect(screen.getByRole("tab", { name: /Compromisos/ })).toHaveAttribute("aria-selected", "true");
  });

  it("lo que deja el enlace a Go/No-Go dice en la línea que está sin decidir, y sin alarma si el plazo está lejos", () => {
    irA("/mi-pipeline?lista=1&filtro=go_no_go");
    pintar({
      items: [item(), { ...SIN_DECIDIR, urgencia: "mes", dias_restantes: 20, cuenta_en: ["go_no_go", "sin_paso"] }],
    });

    expect(filas().queryByText("Mantenimiento S/4")).toBeNull();
    expect(filas().queryByText("Sin decidir")).toBeNull();
    expect(filas().getByText(/Plazo de presentación · Identificada, sin decidir · Adri Speck/)).toBeInTheDocument();
  });
});

describe("AgendaView — lo primero que le falta a la oportunidad", () => {
  it("sin siguiente paso y ya decidida, ofrece apuntarlo desde la fila", () => {
    pintar({ items: [SIN_PASO] });

    expect(filas().queryByRole("button", { name: "Decidir" })).toBeNull();
    // Sigue dejando abrir su ficha.
    pulsar(/^Abrir ficha/, filas());
    expect(push).toHaveBeenCalledWith("/oportunidades/17");

    pulsar("Apuntar acción", filas());
    expect(screen.getByRole("button", { name: "Guardar" })).toBeDisabled();
    escribir("Qué hay que hacer", "  Pedir el pliego técnico  ");
    escribir("Para cuándo", "2026-08-14");
    pulsar("Guardar");

    // Es una tarea de verdad: la API deriva de ella la próxima acción.
    expect(crearTarea).toHaveBeenCalledWith(
      { pursuitId: 17, titulo: "Pedir el pliego técnico", vence: "2026-08-14" },
      expect.anything(),
    );
  });

  it("sin decidir ofrece decidir, antes que apuntar una acción, y lo avisa si queda menos de una semana", () => {
    pintar({ items: [SIN_DECIDIR] });

    expect(filas().getByRole("button", { name: "Decidir" })).toBeInTheDocument();
    expect(filas().queryByRole("button", { name: "Apuntar acción" })).toBeNull();
    expect(filas().getByText("Sin decidir")).toBeInTheDocument();
    // El aviso sustituye a la coletilla: no se dice dos veces.
    expect(filas().queryByText(/Identificada, sin decidir/)).toBeNull();
    pulsar(/^Abrir ficha/, filas());
    expect(push).toHaveBeenCalledWith("/oportunidades/16");
  });

  it("filtrando por «Sin próxima acción», la fila ofrece apuntarla", () => {
    irA("/mi-pipeline?lista=1&filtro=sin_paso");
    pintar({ items: [SIN_DECIDIR] });

    expect(filas().getByRole("button", { name: "Apuntar acción" })).toBeInTheDocument();
    expect(filas().queryByRole("button", { name: "Decidir" })).toBeNull();
  });

  it("el GO con su motivo la lleva a preparar la oferta en un solo cambio", () => {
    pintar({ items: [SIN_DECIDIR] });
    const guardar = () => screen.getByRole("button", { name: "Guardar decisión" });

    pulsar("Decidir", filas());
    expect(guardar()).toBeDisabled();
    pulsar("GO");
    // La API rechaza una decisión sin motivo: ofrecer el botón sería ofrecer un 422.
    expect(guardar()).toBeDisabled();
    escribir("Motivo de la decisión", "  Encaja con la cartera  ");
    fireEvent.click(guardar());

    expect(moverMutate).toHaveBeenCalledWith(
      {
        id: 16,
        status: "preparing",
        decision: "go",
        decision_reason: "Encaja con la cartera",
        expected_version: 3,
      },
      expect.anything(),
    );
  });

  it("el NO-GO la retira, y lo avisa antes de guardar", () => {
    pintar({ items: [SIN_DECIDIR] });

    pulsar("Decidir", filas());
    pulsar("NO-GO");
    escribir("Motivo de la decisión", "Sin solvencia técnica");
    expect(screen.getByText(/se retira y sale de la agenda\. No se puede reabrir/)).toBeInTheDocument();
    // Escribir el motivo no basta: sin causa no se sabe qué contar.
    expect(screen.getByRole("button", { name: "Guardar decisión" })).toBeDisabled();
    pulsar("Solvencia");
    pulsar("Guardar decisión");

    expect(moverMutate).toHaveBeenCalledWith(
      {
        id: 16,
        status: "withdrawn",
        outcome: "cancelled",
        outcome_reason_code: "solvencia",
        decision: "no_go",
        decision_reason: "Sin solvencia técnica",
        expected_version: 3,
      },
      expect.anything(),
    );
  });
});

describe("AgendaView — plazos que ya no obligan", () => {
  it("el plazo pasado sin oferta tiene su tramo, y cancelar el diálogo de retirarla no la toca", () => {
    pintar({ items: [PASADO] });

    expect(screen.getByText(/Por cerrar · 1/)).toBeInTheDocument();
    expect(screen.queryByText(/Vencidas/)).toBeNull();
    // Con una sola no hay acción en bloque.
    expect(screen.queryByRole("button", { name: /Retirar las/ })).toBeNull();

    pulsar("No nos presentamos", filas());
    // Con un diálogo abierto las teclas son del diálogo.
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Enter" });
    expect(push).not.toHaveBeenCalled();
    pulsar("Cancelar");
    expect(moverAsync).not.toHaveBeenCalled();
    expect(screen.queryByRole("dialog")).toBeNull();

    // Si sí se presentó, la fila lleva a la ficha para registrarlo.
    pulsar(/^Abrir ficha/, filas());
    expect(push).toHaveBeenCalledWith("/oportunidades/19");
  });

  it("«No nos presentamos» la retira con su causa, y solo tras confirmarlo", async () => {
    pintar({ items: [PASADO] });

    pulsar("No nos presentamos", filas());
    // Retirar no se deshace: la API no reabre una oportunidad retirada.
    expect(moverAsync).not.toHaveBeenCalled();
    const dialogo = within(screen.getByRole("dialog", { name: "Retirar la oportunidad" }));
    expect(dialogo.getByText("Soporte Basis del SMS")).toBeInTheDocument();
    // CU-06: ninguna causa viene puesta, y sin ella no se retira.
    expect(dialogo.queryByRole("button", { pressed: true })).toBeNull();
    expect(dialogo.getByRole("button", { name: "Retirar" })).toBeDisabled();
    pulsar("Se nos pasó", dialogo);
    escribir("Nota de la retirada", " Era agosto ");
    pulsar("Retirar", dialogo);

    expect(moverAsync).toHaveBeenCalledWith({
      id: 19,
      status: "withdrawn",
      outcome: "cancelled",
      outcome_reason_code: "no_presentada",
      outcome_reason: "Era agosto",
      expected_version: 4,
    });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("la oferta presentada espera resolución, sin pintarse como vencida, y solo ofrece abrir su ficha", () => {
    pintar({ items: [PRESENTADA] });

    expect(screen.getByText(/Presentadas, a la espera · 1/)).toBeInTheDocument();
    expect(screen.queryByText(/Vencidas/)).toBeNull();
    expect(filas().getByText("presentada")).toBeInTheDocument();
    // «−3 d» diría que llega tarde; no llega tarde, está entregada.
    expect(filas().queryByText("−3 d")).toBeNull();
    expect(filas().queryByRole("button", { name: "Registrar resultado" })).toBeNull();
    expect(filas().getByRole("button", { name: /^Abrir ficha/ })).toBeInTheDocument();
  });

  it("la presentada sobre una licitación adjudicada pide registrar el resultado", () => {
    pintar({ items: [{ ...PRESENTADA, ...ADJUDICADA_A_INDRA }] });

    expect(filas().getByText(/Adjudicada a Indra/)).toBeInTheDocument();
    pulsar("Registrar resultado", filas());
    expect(push).toHaveBeenCalledWith("/oportunidades/18");
  });

  it("la oportunidad sobre una licitación adjudicada va a «Por cerrar», aunque no tenga plazo", () => {
    pintar({ items: [RESUELTA] });

    expect(screen.getByText(/Por cerrar · 1/)).toBeInTheDocument();
    expect(screen.queryByText(/Sin fecha/)).toBeNull();
    // Sin días que contar, el aviso dice en qué quedó la licitación; y en la
    // línea va delante de todo, porque en móvil se corta por la derecha.
    expect(filas().getByText("adjudicada")).toBeInTheDocument();
    expect(
      filas().getByText(/^Adjudicada a Indra, Accenture · Plazo de presentación · Identificada/),
    ).toBeInTheDocument();
    // Lo que toca es cerrarla: ni decidir ni planificar el siguiente paso.
    expect(filas().getByRole("button", { name: "No nos presentamos" })).toBeInTheDocument();
    expect(filas().queryByRole("button", { name: "Decidir" })).toBeNull();
    expect(filas().queryByRole("button", { name: "Apuntar acción" })).toBeNull();

    expect(inspector().queryByPlaceholderText("Añadir una tarea")).toBeNull();
    expect(inspector().queryByText("Próxima acción")).toBeNull();
    expect(inspector().getByText("Indra, Accenture")).toBeInTheDocument();
    expect(inspector().getByText("Resuelta")).toBeInTheDocument();
    expect(inspector().getByRole("button", { name: "No nos presentamos" })).toBeInTheDocument();
  });

  it.each([
    [
      "sin adjudicatario publicado, dice en qué quedó la licitación",
      { ...RESUELTA, adjudicatario: null, expediente_estado: "ANUL" },
      "anulada",
      /^Licitación anulada · Plazo de presentación · /,
    ],
    [
      "con el plazo pasado y además adjudicada, conserva los días y dice a quién",
      { ...PASADO, ...ADJUDICADA_A_INDRA },
      "−12 d",
      /Adjudicada a Indra/,
    ],
  ])("%s", (_caso, fila, aviso, linea) => {
    pintar({ items: [fila] });

    expect(filas().getByText(aviso)).toBeInTheDocument();
    expect(filas().getByText(linea)).toBeInTheDocument();
  });
});

describe("AgendaView — los contratos propios que aún no piden nada (CU-08)", () => {
  const cartera = () => screen.getByRole("link", { name: "Todos tus contratos" });

  it("no salen ni cuentan: el pie dice cuántos son y lleva a la cartera", () => {
    pintar({ items: [item(), CONTRATO_LEJANO] });

    expect(screen.queryByText("Puesto de usuario de la Diputación")).toBeNull();
    expect(screen.queryByText(/Más adelante/)).toBeNull();
    expect(screen.getByRole("tab", { name: /Compromisos/ })).toHaveTextContent("1");
    expect(screen.getByText("1 contrato tuyo aún no pide nada.")).toBeInTheDocument();
    expect(cartera()).toHaveAttribute("href", "/oportunidades?vista=cartera");
  });

  it("los que ya piden algo siguen ahí: por preparar, publicado, a menos de un mes y sin fecha de fin", () => {
    const publicado = { ...CONTRATO_PUBLICADO, licitacion_id: "CON-5", cartera_id: 10 };
    pintar({ items: [{ ...CONTRATO_VENTANA, urgencia: "vencida" }, publicado, CONTRATO_RENOVADO, CONTRATO_SIN_FIN] });

    expect(filas().getAllByRole("button", { name: /^(Contrato|Nuevo concurso): / })).toHaveLength(4);
    expect(screen.queryByText(/aún no piden? nada/)).toBeNull();
  });

  it("si son los únicos, la agenda vacía lo dice en vez de callarlos", () => {
    pintar({ items: [CONTRATO_LEJANO, { ...CONTRATO_LEJANO, licitacion_id: "CON-4", cartera_id: 9 }] });

    expect(screen.getByText("Sin compromisos por delante")).toBeInTheDocument();
    expect(screen.getByText("2 contratos tuyos aún no piden nada.")).toBeInTheDocument();
    expect(cartera()).toBeInTheDocument();
  });

  it.each(["?lista=1&filtro=sin_paso", "?carril=triaje"])("con %s no hay pie: habla de otra lista", (query) => {
    irA(`/mi-pipeline${query}`);
    pintar({ items: [SIN_PASO, SENAL, CONTRATO_LEJANO] });
    expect(screen.queryByText(/aún no pide nada/)).toBeNull();
  });
});

describe("AgendaView — la renovación anticipada no es un plazo perdido (CU-43)", () => {
  it("dice cuándo toca moverse y quién lo tiene, y ofrece apuntar la acción", () => {
    pintar({ items: [ANTICIPADA] });

    const linea =
      /^Preparar el nuevo concurso · lo tiene Indra · se espera hacia mar 2027 · fin del contrato, 1 feb 2027 · /;
    expect(filas().getByText(linea)).toBeInTheDocument();
    expect(filas().getByText("toca ya")).toBeInTheDocument();
    expect(filas().queryByText(/Adjudicada a/)).toBeNull();
    expect(filas().getByRole("button", { name: /^Renovación anticipada: Servicio de CAU/ })).toBeInTheDocument();
    expect(filas().getByRole("button", { name: "Apuntar acción" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "No nos presentamos" })).toBeNull();
  });

  it("el inspector enseña cuándo se espera el concurso y el fin del contrato, no una presentación", () => {
    pintar({ items: [ANTICIPADA] });

    expect(inspector().queryByText("Presentación")).toBeNull();
    expect(inspector().getByText("Nuevo concurso")).toBeInTheDocument();
    expect(inspector().getByText("se espera hacia mar 2027")).toBeInTheDocument();
    expect(inspector().getByText("entre nov 2026 y jul 2027")).toBeInTheDocument();
    expect(inspector().getByText("Fin del contrato")).toBeInTheDocument();
    expect(inspector().getByText("fecha estimada por duración")).toBeInTheDocument();
    // Quién lo tiene, sí; que «la licitación» esté adjudicada es de la vez pasada.
    expect(inspector().getByText("Lo tiene")).toBeInTheDocument();
    expect(inspector().queryByText("Licitación")).toBeNull();
  });

  it("si el nuevo concurso ya ha salido, da su último día y lleva a él", () => {
    const publicado = { relicitacion_licitacion_id: "EXP-8-BIS", relicitacion_limite: "2026-08-25" };
    pintar({ items: [{ ...ANTICIPADA, ...publicado, due_date: "2026-08-25", dias_restantes: 12 }] });

    expect(filas().getByText(/^Plazo del nuevo concurso · lo tiene Indra · fin del contrato, /)).toBeInTheDocument();
    expect(inspector().getByText("25 ago 2026")).toBeInTheDocument();
    expect(inspector().getByText("Ya ha salido: ver el concurso")).toBeInTheDocument();
    expect(inspector().queryByText(/se espera/)).toBeNull();
  });

  it("dentro del margen dice que se espera ya, no un mes que puede haber pasado", () => {
    vi.setSystemTime(new Date("2027-04-10T09:00:00Z"));
    pintar({ items: [ANTICIPADA] });

    expect(filas().getByText(/ · se espera ya · /)).toBeInTheDocument();
    expect(inspector().getByText("se espera ya")).toBeInTheDocument();
    expect(screen.queryByText(/hacia mar 2027/)).toBeNull();
  });

  it("su tarea tampoco llama «Presentación» al nuevo concurso", () => {
    pintar({ items: [{ ...TAREA, pursuit_id: 20 }, ANTICIPADA] });

    expect(inspector().getByRole("heading", { name: /Pedir el certificado/ })).toBeInTheDocument();
    expect(inspector().queryByText("Presentación")).toBeNull();
    expect(inspector().getByText("Nuevo concurso")).toBeInTheDocument();
  });

  it.each([
    [
      "sin fecha de fin",
      { fecha_fin_efectiva: null, fecha_fin_origen: "desconocida", relicitacion_hasta: null },
      "Nuevo concurso sin estimar · lo tiene Indra · sin fecha de fin publicada",
    ],
    [
      "con el margen pasado",
      { fecha_fin_efectiva: "2026-05-31", fecha_fin_origen: "real", relicitacion_hasta: "2026-07-01" },
      "Se esperaba el nuevo concurso hasta jul 2026 · lo tiene Indra · fin del contrato, 31 may 2026",
    ],
  ])("%s lo dice, en vez de quedarse sin día", (_caso, datos, dice) => {
    const sinDia = { due_date: null, dias_restantes: null, urgencia: "sin_fecha", banda: "sin_fecha" } as const;
    pintar({ items: [{ ...ANTICIPADA, ...sinDia, ...datos }] });

    expect(filas().getByText(new RegExp(`^${dice} · `))).toBeInTheDocument();
  });

  it("«Retirar las N» no se la lleva por delante", () => {
    pintar({ items: [ANTICIPADA, PASADO, PASADO_2] });
    expect(screen.getByRole("button", { name: "Retirar las 2" })).toBeInTheDocument();
  });
});

describe("AgendaView — con el rol de solo lectura", () => {
  const nombres = (zona: ReturnType<typeof filas>) =>
    zona.getAllByRole("button").map((boton) => boton.getAttribute("aria-label") ?? boton.textContent);

  beforeEach(() => {
    rol.activo = "viewer";
  });

  it("mientras no se sabe el rol, la fila ya ofrece lo suyo: el botón no cambia bajo el cursor", () => {
    rol.activo = undefined;
    pintar({ items: [TAREA] });
    expect(filas().getByRole("button", { name: /Completar/ })).toBeInTheDocument();
  });

  it("en los compromisos cada fila se abre, y nada escribe ni se anuncia", () => {
    pintar({ items: [TAREA, SIN_DECIDIR, SIN_PASO, PASADO, PASADO_2, CONTRATO_VENTANA, CONTRATO_SIN_FIN] });

    expect(filas().getAllByRole("button", { name: "Ver contrato" })).toHaveLength(2);
    expect(filas().getAllByRole("button", { name: "Abrir ficha" })).toHaveLength(5);
    const escribe = /Completar|Decidir|Apuntar|No nos presentamos|Preparar renovación|Poner fecha|Retirar/;
    for (const nombre of [...nombres(filas()), ...nombres(inspector())]) expect(nombre).not.toMatch(escribe);
    expect(screen.queryByRole("button", { name: /Retirar las/ })).toBeNull();
    expect(screen.queryByText("completar tarea")).toBeNull();

    fireEvent.keyDown(window, { key: "c" });
    expect(actualizarTarea).not.toHaveBeenCalled();
  });

  it("sin reglas no le pide crear una", () => {
    pintar({ items: [TAREA], reglas_activas: 0 });
    expect(screen.getByText("Aún no llega nada por triar.")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Crea tu primera regla/ })).toBeNull();
  });

  it("una señal se lee: ni con sus botones ni con S o X se abre o se descarta", () => {
    irA("/mi-pipeline?carril=triaje");
    pintar();
    for (const nombre of ["Abrir oportunidad", "Descartar señal", /Posponer/])
      expect(screen.queryByRole("button", { name: nombre })).toBeNull();

    fireEvent.keyDown(window, { key: "s" });
    fireEvent.keyDown(window, { key: "x" });
    expect(createPursuit).not.toHaveBeenCalled();
    expect(dismissMutate).not.toHaveBeenCalled();

    pulsar("Abrir ficha", filas());
    expect(new URLSearchParams(window.location.search).get("ver")).toBe("SEN-1");
  });
});

describe("AgendaView — cerrar varias de una vez", () => {
  function abrirRetirada() {
    pintar({ items: [PASADO, PASADO_2, RESUELTA] });
    pulsar("Retirar las 3");
    const dialogo = within(screen.getByRole("dialog", { name: "Retirar las oportunidades" }));
    pulsar("No encaja", dialogo);
    return dialogo;
  }

  it("las retira todas con una sola confirmación, cada una con su versión", async () => {
    const dialogo = abrirRetirada();
    expect(dialogo.getAllByRole("checkbox")).toHaveLength(3);
    expect(moverAsync).not.toHaveBeenCalled();

    pulsar("Retirar 3", dialogo);

    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("3 oportunidades retiradas"));
    const retirada = { status: "withdrawn", outcome: "cancelled", outcome_reason_code: "no_encaja" };
    expect(moverAsync.mock.calls).toEqual([
      [expect.objectContaining({ ...retirada, id: 19, expected_version: 4 })],
      [expect.objectContaining({ ...retirada, id: 14, expected_version: 2 })],
      [expect.objectContaining({ ...retirada, id: 15, expected_version: 6 })],
    ]);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("deja fuera la que sí se presentó, y sin ninguna marcada no hay nada que retirar", async () => {
    const dialogo = abrirRetirada();
    const casillas = dialogo.getAllByRole("checkbox");

    casillas.forEach((casilla) => fireEvent.click(casilla));
    expect(dialogo.getByRole("button", { name: "Retirar" })).toBeDisabled();

    casillas.forEach((casilla) => fireEvent.click(casilla));
    fireEvent.click(dialogo.getByRole("checkbox", { name: "Licencias SAP del Ayuntamiento" }));
    pulsar("Retirar 2", dialogo);

    await waitFor(() => expect(toast.success).toHaveBeenCalled());
    expect(moverAsync.mock.calls.map(([llamada]) => llamada.id)).toEqual([19, 15]);
  });

  it("si una falla, lo dice y no da las demás por perdidas", async () => {
    moverAsync.mockResolvedValueOnce({}).mockRejectedValueOnce(new Error("conflicto"));
    pulsar("Retirar 3", abrirRetirada());

    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith(
        "1 de 3 no se pudo retirar",
        expect.objectContaining({ description: expect.stringContaining("Licencias SAP del Ayuntamiento") }),
      ),
    );
    // No se corta en el primer fallo: las otras dos se retiran igual.
    expect(moverAsync).toHaveBeenCalledTimes(3);
    expect(toast.success).not.toHaveBeenCalled();
  });
});

it("AgendaView — el contrato sin fecha de fin ofrece ponerla desde la fila, que es lo que le falta", () => {
  pintar({ items: [CONTRATO_SIN_FIN] });

  pulsar(/^Ver contrato/, filas());
  expect(push).toHaveBeenCalledWith("/oportunidades/92");

  pulsar("Poner fecha de fin", filas());
  expect(screen.getByRole("button", { name: "Guardar" })).toBeDisabled();
  escribir("Fecha de fin del contrato", "2027-06-30");
  pulsar("Guardar");

  expect(fijarFechaFin).toHaveBeenCalledWith({ carteraId: 8, fechaFin: "2027-06-30" }, expect.anything());
});

describe("AgendaView — la próxima acción a medias", () => {
  const manual = (pursuit_id: number, next_action: string, version = 2) =>
    item({ ...TAREA, tarea_id: null, tarea_texto: next_action, next_action, pursuit_id, version });
  const campo = () => inspector().getByLabelText("Editar la próxima acción a mano");
  const redactar = (value: string) => fireEvent.change(campo(), { target: { value } });

  it("cambiar de fila no tira lo escrito: al volver se recupera", () => {
    pintar({ items: [manual(41, "Llamar al órgano"), manual(42, "Pedir pliego")] });

    fireEvent.click(filaDe("Llamar al órgano"));
    redactar("Llamar al órgano y pedir aclaración");
    expect(inspector().getByText("Cambios sin guardar")).toBeInTheDocument();

    fireEvent.click(filaDe("Pedir pliego"));
    expect(campo()).toHaveValue("Pedir pliego");

    fireEvent.click(filaDe("Llamar al órgano"));
    expect(campo()).toHaveValue("Llamar al órgano y pedir aclaración");
    expect(inspector().getByText("Borrador sin guardar, recuperado")).toBeInTheDocument();
  });

  it("si el servidor cambió el valor entretanto, el borrador no lo pisa", () => {
    const { rerender } = pintar({ items: [manual(43, "Llamar al órgano"), manual(44, "Pedir pliego")] });

    fireEvent.click(filaDe("Llamar al órgano"));
    redactar("Mi borrador");
    fireEvent.click(filaDe("Pedir pliego"));

    agendaState.data = payload({ items: [manual(43, "Lo cambió otra persona", 3), manual(44, "Pedir pliego")] });
    rerender(<AgendaView />);
    fireEvent.click(filaDe("Lo cambió otra persona"));
    expect(campo()).toHaveValue("Lo cambió otra persona");
  });

  describe("mientras se guarda", () => {
    // Lo que hace el hook al contestar la API, antes de releer la agenda.
    const responderGuardado = () => act(() => updatePursuit.alAceptar!());

    /** Escribe `texto` y pulsa «Guardar». `llega` pinta la acción y la versión que manda después la API. */
    function guardar(pursuitId: number, texto: string) {
      const { rerender } = pintar({ items: [manual(pursuitId, "Enviar borrador", 1)] });
      redactar(texto);
      pulsar("Guardar", inspector());
      return (accion: string, version: number) => {
        agendaState.data = payload({ items: [manual(pursuitId, accion, version)] });
        rerender(<AgendaView />);
      };
    }

    it("no pierde el texto nuevo editado con el guardado pendiente", () => {
      const llega = guardar(901, "Llamar al cliente");
      // Sin callbacks: los de `mutate` se pierden si la relectura remonta el editor.
      expect(updatePursuit.mutate).toHaveBeenCalledWith({
        next_action: "Llamar al cliente",
        next_action_due: "2026-08-15",
        expected_version: 1,
      });

      updatePursuit.isPending = true;
      llega("Enviar borrador", 1);
      expect(inspector().getByRole("button", { name: "Guardando…" })).toBeDisabled();
      redactar("Llamar al cliente y confirmar pliego");

      updatePursuit.isPending = false;
      responderGuardado();
      expect(toast.success).toHaveBeenCalledWith("Próxima acción guardada");
      expect(campo()).toHaveValue("Llamar al cliente y confirmar pliego");

      llega("Llamar al cliente", 2);
      expect(campo()).toHaveValue("Llamar al cliente y confirmar pliego");
      expect(inspector().getByText("Borrador sin guardar, recuperado")).toBeInTheDocument();
      expect(inspector().getByRole("button", { name: "Guardar" })).toBeEnabled();
    });

    it("lo escrito entre la respuesta y la relectura de la agenda tampoco se pierde", () => {
      const llega = guardar(904, "Llamar al cliente");
      responderGuardado();
      redactar("Llamar al cliente el lunes");
      llega("Llamar al cliente", 2);

      expect(campo()).toHaveValue("Llamar al cliente el lunes");
    });

    it("conserva también el borrador si se vuelve al valor original", () => {
      const llega = guardar(902, "Cambio temporal");
      redactar("Enviar borrador");
      responderGuardado();
      llega("Cambio temporal", 2);

      expect(campo()).toHaveValue("Enviar borrador");
      expect(inspector().getByText("Borrador sin guardar, recuperado")).toBeInTheDocument();
    });

    it("limpia el borrador si no se editó nada más", () => {
      const llega = guardar(903, "Acción guardada");
      responderGuardado();
      llega("Acción guardada", 2);

      expect(campo()).toHaveValue("Acción guardada");
      expect(inspector().queryByText("Borrador sin guardar, recuperado")).not.toBeInTheDocument();
      expect(inspector().getByRole("button", { name: "Guardar" })).toBeDisabled();
    });
  });
});
