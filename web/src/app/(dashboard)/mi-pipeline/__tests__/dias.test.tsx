import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { PipelineAgenda, PipelineAgendaItem } from "@/hooks/use-pursuits";

/**
 * La agenda por días: la tira lleva a cada día, los filtros recortan y los
 * botones llaman a las mismas mutaciones que la lista. El reparto está en
 * `reparto.test.ts` y los textos en `texto.test.ts`; lo que hace cada botón, en
 * `agenda-view.test.tsx`.
 */

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

const { agendaState, tareaState, actualizarTarea, moverMutate, createPursuit, rol } = vi.hoisted(() => ({
  rol: { activo: "member" as string | undefined },
  agendaState: {
    data: undefined as unknown,
    dataUpdatedAt: 0,
    isPending: false,
    error: null as unknown,
    refetch: vi.fn(),
  },
  tareaState: { isPending: false, variables: undefined as { taskId: number } | undefined },
  actualizarTarea: vi.fn(),
  moverMutate: vi.fn(),
  createPursuit: vi.fn(),
}));

vi.mock("@/hooks/use-cartera", () => ({
  usePrepararRenovacion: () => ({ mutate: vi.fn(), isPending: false, error: null }),
  useFijarFechaFin: () => ({ mutate: vi.fn(), isPending: false }),
}));
vi.mock("@/hooks/use-organization", () => ({
  useRolActivo: () => rol.activo,
  usePuedeEscribir: () => rol.activo !== undefined && rol.activo !== "viewer",
  useActiveOrganizationId: () => 7,
  useOrganizationMembers: () => ({ data: [] }),
  useOrganizationStore: (selector: (s: unknown) => unknown) => selector({ setActiveOrganizationId: vi.fn() }),
}));
vi.mock("@/hooks/use-radar", () => ({
  useDismissRadarTender: () => ({ mutate: vi.fn() }),
  useRestoreRadarTender: () => ({ mutate: vi.fn() }),
}));
vi.mock("@/hooks/use-pursuits", async (original) => ({
  ...(await original<typeof import("@/hooks/use-pursuits")>()),
  usePipelineAgenda: () => agendaState,
  useCreatePursuit: () => ({ mutateAsync: createPursuit, isPending: false }),
  useUpdatePursuit: () => ({ mutate: vi.fn(), isPending: false }),
  useMoverPursuit: () => ({ mutate: moverMutate, mutateAsync: vi.fn(), isPending: false }),
}));
vi.mock("@/hooks/use-pursuit-tasks", () => ({
  usePursuitTasks: () => ({ data: [], isPending: false, error: null }),
  useCrearTarea: () => ({ mutate: vi.fn(), isPending: false }),
  useActualizarTarea: () => ({ mutate: actualizarTarea, ...tareaState }),
  tareaAbierta: () => true,
}));
const ambito = vi.hoisted(() => ({ tecnologias: [] as string[], ccaas: [] as string[] }));
vi.mock("@/lib/filters", () => ({ useFilters: () => ambito }));

import AgendaView from "../_components/agenda-view";
import { irA, router } from "@/test/navegacion-superficial";

let siguiente = 0;

/** Una oferta a `dias` vista, con el tramo que le pondría la API. Hoy es jueves 31 de diciembre. */
function oferta(dias: number | null, datos: Partial<PipelineAgendaItem> = {}): PipelineAgendaItem {
  siguiente += 1;
  const banda =
    dias == null
      ? "sin_fecha"
      : dias < 0
        ? "vencida"
        : dias === 0
          ? "hoy"
          : dias <= 7
            ? "semana"
            : dias <= 30
              ? "mes"
              : "despues";
  return {
    kind: "pursuit",
    urgencia: banda,
    banda,
    due_kind: "plazo",
    due_date: dias == null ? null : new Date(Date.UTC(2026, 11, 31 + dias)).toISOString().slice(0, 10),
    dias_restantes: dias,
    licitacion_id: `EXP-${siguiente}`,
    pursuit_id: siguiente,
    titulo: `Expediente ${siguiente}`,
    organo: `Órgano ${siguiente}`,
    importe_eur: 132_800,
    status: "preparing",
    decision: "go",
    version: 1,
    cuenta_en: [],
    ...datos,
  } as PipelineAgendaItem;
}

const sinDecidir = (dias: number, datos: Partial<PipelineAgendaItem> = {}) =>
  oferta(dias, { decision: "pending", cuenta_en: ["go_no_go"], ...datos });
const tarea = (dias: number | null, texto: string, datos: Partial<PipelineAgendaItem> = {}) =>
  oferta(dias, { kind: "tarea", due_kind: "accion", tarea_id: ++siguiente, tarea_texto: texto, ...datos });
const porCerrar = () => oferta(-12, { banda: "plazo_pasado", cuenta_en: ["plazo_pasado"] });
const presentada = (datos: Partial<PipelineAgendaItem> = {}) =>
  oferta(null, { banda: "en_resolucion", status: "submitted", organo: "Ayuntamiento de Madrid", ...datos });
/** Un contrato propio cuyo nuevo concurso ya toca preparar; acaba en `fin`. */
const contrato = (organo: string, fin: string, datos: Partial<PipelineAgendaItem> = {}) =>
  oferta(-10, {
    kind: "contrato",
    due_kind: "relicitacion",
    banda: "mes",
    status: null,
    decision: null,
    pursuit_id: null,
    cartera_id: ++siguiente,
    organo,
    fecha_fin_efectiva: fin,
    fecha_fin_origen: "duracion",
    ...datos,
  });

const CERO = {
  plazo_semana: 0,
  plazo_semana_importe_eur: 0,
  accion_vencida: 0,
  go_no_go: 0,
  sin_paso: 0,
  plazo_pasado: 0,
};

function datos(items: PipelineAgendaItem[], otros: Partial<PipelineAgenda> = {}) {
  return { organization_id: 3, items, contadores: CERO, reglas_activas: 1, ...otros };
}

/** Pinta la agenda con lo que manda la API; `llega` simula la respuesta siguiente. */
function pintar(items: PipelineAgendaItem[], otros: Partial<PipelineAgenda> = {}) {
  agendaState.data = datos(items, otros);
  const { rerender } = render(<AgendaView />);
  return {
    llega: (nuevos: PipelineAgendaItem[]) => {
      agendaState.data = datos(nuevos, otros);
      rerender(<AgendaView />);
    },
  };
}

const tira = () => within(screen.getByRole("group", { name: "Los próximos 14 días" }));
const dia = (nombre: RegExp) => tira().getByRole("button", { name: nombre });
const bloque = (nombre: string) => screen.getByRole("region", { name: nombre });
const filtros = () => within(screen.getByRole("group", { name: "Qué se ve" }));
const filtro = (nombre: RegExp) => filtros().getByRole("button", { name: nombre });
const filas = () => [...document.querySelectorAll<HTMLElement>("[data-fila]")].map((f) => f.getAttribute("aria-label"));
const pie = () => within(document.querySelector('[data-slot="agenda-pie"]') as HTMLElement);
const lista = () => document.querySelector('[data-slot="agenda-filas"]');

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-12-31T09:00:00Z") });
  agendaState.isPending = false;
  agendaState.dataUpdatedAt = 0;
  agendaState.error = null;
  Object.assign(tareaState, { isPending: false, variables: undefined });
  ambito.tecnologias = [];
  rol.activo = "member";
  irA("/mi-pipeline");
});
afterEach(() => {
  vi.useRealTimers();
  vi.clearAllMocks();
});

describe("Por días — la tira", () => {
  it("cada día dice lo que tiene, y solo hoy es hoy", () => {
    pintar([oferta(5), sinDecidir(5), tarea(7, "Oferta económica")]);
    expect(tira().getAllByRole("button", { name: /: / })).toHaveLength(14);
    expect(dia(/^Martes 5/)).toHaveAccessibleName("Martes 5 de enero: 1 por decidir, 1 oferta por presentar");
    expect(dia(/^Jueves 7/)).toHaveAccessibleName("Jueves 7 de enero: 1 tarea");
    expect(dia(/^Viernes 8/)).toHaveAccessibleName("Viernes 8 de enero: nada");
    expect(dia(/^Hoy/)).toHaveAttribute("aria-current", "date");
    expect(document.querySelectorAll('[data-dia][aria-current="date"]')).toHaveLength(1);
  });

  it("pulsar un día lleva el foco a su bloque y lo marca; uno vacío, al hueco que lo cuenta", () => {
    pintar([oferta(5), oferta(12)]);
    fireEvent.click(dia(/^Martes 12/));
    expect(document.activeElement).toBe(bloque("Martes 12"));
    expect(bloque("Martes 12")).toHaveAttribute("data-elegido");

    fireEvent.click(dia(/^Viernes 8/));
    expect(document.activeElement).toHaveTextContent("Nada del miércoles 6 al lunes 11");
    expect(document.querySelectorAll("[data-elegido]")).toHaveLength(1);
  });

  it("pulsar otra vez el mismo día vuelve a llevar a él, y lo que llegue luego no mueve el foco", () => {
    const { llega } = pintar([oferta(5)]);
    fireEvent.click(dia(/^Martes 5/));
    dia(/^Martes 5/).focus();
    fireEvent.click(dia(/^Martes 5/));
    expect(document.activeElement).toBe(bloque("Martes 5"));
    dia(/^Hoy/).focus();
    llega([oferta(5)]);
    expect(document.activeElement).toBe(dia(/^Hoy/));
  });

  it("al plegar la segunda semana, la parada del tabulador vuelve a un día que se ve", () => {
    pintar([oferta(5)]);
    fireEvent.click(screen.getByRole("button", { name: "7 días más" }));
    dia(/^Sábado 9/).focus();
    fireEvent.click(screen.getByRole("button", { name: "Solo 7 días" }));
    expect(dia(/^Hoy/).tabIndex).toBe(0);
  });

  it("pulsar un día que el filtro esconde quita el filtro", () => {
    irA("/mi-pipeline?filtro=go_no_go");
    pintar([sinDecidir(5), oferta(12)]);
    expect(screen.queryByRole("region", { name: "Martes 12" })).toBeNull();
    fireEvent.click(dia(/^Martes 12/));
    expect(window.location.search).toBe("");
    expect(document.activeElement).toBe(bloque("Martes 12"));
  });

  it("es una sola parada de tabulador, y las flechas van por días y por semanas", () => {
    pintar([oferta(5)]);
    const paradas = () =>
      tira()
        .getAllByRole("button")
        .filter((boton) => boton.tabIndex === 0);
    expect(paradas()).toEqual([dia(/^Hoy/)]);
    const tecla = (key: string, mas = {}) => fireEvent.keyDown(document.activeElement!, { key, ...mas });
    dia(/^Hoy/).focus();
    tecla("ArrowRight");
    expect(document.activeElement).toBe(dia(/^Viernes 1/));
    tecla("ArrowDown");
    expect(document.activeElement).toBe(dia(/^Viernes 8/));
    tecla("End");
    tecla("ArrowRight");
    expect(document.activeElement).toBe(dia(/^Miércoles 13/));
    expect(paradas()).toEqual([dia(/^Miércoles 13/)]);
    tecla("ArrowLeft", { altKey: true });
    expect(document.activeElement).toBe(dia(/^Miércoles 13/));
  });

  it("con la pestaña abierta de un día para otro, cambiar de ámbito no devuelve la agenda a ayer", () => {
    const de = (momento: string) => new Date(momento).getTime();
    agendaState.dataUpdatedAt = de("2026-12-31T09:00:00Z");
    const { llega } = pintar([oferta(0)]);
    expect(bloque("Hoy")).toHaveTextContent("Jueves 31 de diciembre");
    agendaState.dataUpdatedAt = de("2027-01-01T09:00:00Z");
    llega([oferta(0)]);
    // Con otra clave, React Query enseña la respuesta anterior y dice que llegó en el instante 0.
    agendaState.dataUpdatedAt = 0;
    llega([oferta(0)]);
    expect(bloque("Hoy")).toHaveTextContent("Viernes 1 de enero");
  });
});

describe("Por días — la lista", () => {
  it("va en orden: lo atrasado, hoy, lo que pasó de plazo y los días que vienen", () => {
    pintar([oferta(20, { organo: "D" }), porCerrar(), tarea(-1, "A"), oferta(2, { organo: "C" }), tarea(0, "B")]);
    expect(screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent)).toEqual([
      "Atrasado",
      "Hoy",
      "Pasó el plazo",
      "Sábado 2",
      "20 de enero",
    ]);
  });

  it("hoy sale aunque esté vacío, y dice qué es lo siguiente", () => {
    pintar([oferta(5)]);
    expect(bloque("Hoy")).toHaveTextContent("Nada para hoy. Lo siguiente, el martes 5.");
  });

  it("el botón de la banda lleva a la primera que cierra sin decidir", () => {
    const urge = sinDecidir(3, { organo: "Junta de Andalucía", cuenta_en: ["plazo_semana", "go_no_go"] });
    pintar([urge, oferta(1, { cuenta_en: ["plazo_semana"] })]);
    expect(screen.getByRole("link", { name: "Decidir si te presentas" })).toHaveAttribute(
      "href",
      `/oportunidades/${urge.pursuit_id}`,
    );
    expect(screen.getByText("Junta de Andalucía cierra el domingo 3 y aún está sin decidir.")).toBeInTheDocument();
  });

  it("con «Solo lectura» cada fila se abre, y nada decide, completa ni retira", () => {
    rol.activo = "viewer";
    const urge = sinDecidir(3, { cuenta_en: ["plazo_semana", "go_no_go"] });
    pintar([urge, tarea(0, "Llamar"), porCerrar(), porCerrar(), contrato("Renfe", "2027-03-01")]);
    expect(screen.queryByRole("checkbox")).toBeNull();
    expect(screen.queryByRole("button", { name: /^(Decidir|Retirar|No nos presentamos|Preparar)/ })).toBeNull();
    expect(screen.queryByRole("link", { name: /^(Decidir si te presentas|Sí, presentada)$/ })).toBeNull();
    expect(screen.getByRole("link", { name: "Abrir ficha" })).toHaveAttribute(
      "href",
      `/oportunidades/${urge.pursuit_id}`,
    );
    expect(screen.getAllByRole("button", { name: "Abrir ficha" })).toHaveLength(4);
    expect(screen.getByRole("button", { name: "Ver contrato" })).toBeInTheDocument();
  });

  it("mientras el rol carga se ofrece lo de siempre", () => {
    rol.activo = undefined;
    pintar([tarea(0, "Llamar"), contrato("Renfe", "2027-03-01")]);
    expect(screen.getByRole("checkbox", { name: "Completar: Llamar" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Preparar renovación" })).toBeInTheDocument();
  });

  it("vacía y con «Solo lectura» no le pide lo que no puede hacer", () => {
    rol.activo = "viewer";
    pintar([], { reglas_activas: 0 });
    expect(screen.getByText(/^Cuando tu equipo abra oportunidades/)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Crea tu primera regla" })).toBeNull();
  });

  it("completar una tarea la cierra, y el foco pasa a la fila que ocupa su sitio", () => {
    const una = tarea(0, "Llamar al órgano");
    const luego = tarea(0, "Firmar");
    const { llega } = pintar([una, luego]);
    const casilla = screen.getByRole("checkbox", { name: "Completar: Llamar al órgano" });
    casilla.focus();
    fireEvent.click(casilla);
    expect(actualizarTarea).toHaveBeenCalledWith(
      { pursuitId: una.pursuit_id, taskId: una.tarea_id, estado: "hecha" },
      expect.anything(),
    );
    llega([luego]);
    expect(document.activeElement).toBe(screen.getByRole("link", { name: "Firmar" }));
  });

  it("mientras se guarda, la casilla sale marcada y no se completa otra", () => {
    const una = tarea(0, "Llamar");
    Object.assign(tareaState, { isPending: true, variables: { taskId: una.tarea_id } });
    pintar([una, tarea(0, "Firmar")]);
    expect(screen.getByRole("checkbox", { name: "Completar: Llamar" })).toBeChecked();
    fireEvent.click(screen.getByRole("checkbox", { name: "Completar: Firmar" }));
    expect(actualizarTarea).not.toHaveBeenCalled();
  });

  it("la acción escrita a mano no tiene casilla: se edita en su oportunidad", () => {
    const suya = tarea(0, "Preguntar", { tarea_id: null });
    pintar([suya]);
    expect(screen.queryByRole("checkbox")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Editar acción" }));
    expect(router.push).toHaveBeenCalledWith(`/oportunidades/${suya.pursuit_id}`);
  });

  it("si pasó el plazo pregunta si se presentó: sí, en su ficha; no, con su diálogo y el foco de vuelta", async () => {
    const pasada = porCerrar();
    pintar([pasada]);
    const dentro = within(bloque("Pasó el plazo"));
    expect(dentro.getByRole("link", { name: "Sí, presentada" })).toHaveAttribute(
      "href",
      `/oportunidades/${pasada.pursuit_id}`,
    );
    const boton = dentro.getByRole("button", { name: "No nos presentamos" });
    boton.focus();
    fireEvent.click(boton);
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Cancelar" }));
    await waitFor(() => expect(document.activeElement).toBe(boton));
  });

  it("catorce que pasaron de plazo: enseña tres, las demás tras un botón, y se retiran juntas", () => {
    pintar(Array.from({ length: 14 }, porCerrar));
    const dentro = within(bloque("Pasó el plazo"));
    expect(dentro.getAllByRole("listitem")).toHaveLength(3);
    fireEvent.click(dentro.getByRole("button", { name: "Retirar las 14" }));
    expect(within(screen.getByRole("dialog")).getAllByRole("checkbox").length).toBeGreaterThanOrEqual(14);
  });

  it("un día con cuarenta cosas enseña ocho y dice cuántas faltan", () => {
    pintar(Array.from({ length: 40 }, (_, n) => tarea(5, `Tarea ${n + 1}`)));
    const dentro = within(bloque("Martes 5"));
    expect(dentro.getAllByRole("listitem")).toHaveLength(8);
    fireEvent.click(dentro.getByRole("button", { name: "Ver 32 más" }));
    expect(dentro.getAllByRole("listitem")).toHaveLength(40);
  });
});

describe("Por días — los filtros", () => {
  const TODOS = [
    tarea(-1, "Certificado", { cuenta_en: ["accion_vencida"] }),
    oferta(3, { organo: "Teruel", cuenta_en: ["plazo_semana"] }),
    sinDecidir(6, { organo: "Huesca", cuenta_en: ["plazo_semana", "go_no_go"] }),
    oferta(20, { organo: "Soria", cuenta_en: ["sin_paso"] }),
    contrato("Metro", "2027-06-01"),
    presentada(),
  ];

  it("cada uno dice cuántas filas deja, y dejan esas", () => {
    pintar(TODOS);
    expect(
      filtros()
        .getAllByRole("button")
        .map((b) => b.textContent),
    ).toEqual(["Todo4", "Por decidir1", "Por presentar2", "Tareas y plazos1", "Solo míos"]);
    fireEvent.click(filtro(/^Por presentar/));
    expect(window.location.search).toBe("?filtro=presentar");
    expect(filtro(/^Por presentar/)).toHaveAttribute("aria-pressed", "true");
    expect(filas().filter(Boolean)).toEqual(["Presentar la oferta · Teruel", "Presentar la oferta · Soria"]);
    // Lo de al lado no es de un día: los filtros de los días no lo tocan.
    expect(bloque("Contratos por renovar 1")).toBeInTheDocument();
    expect(screen.queryByText(/^Nada d?el /)).toBeNull();

    fireEvent.click(filtro(/^Todo/));
    expect(window.location.search).toBe("");
  });

  it.each([
    ["plazo_semana", "Por presentar en 7 días2", 2],
    ["accion_vencida", "Acciones vencidas o de hoy1", 1],
    ["sin_paso", "Sin próxima acción1", 1],
  ] as const)("el contador %s de un enlace sale puesto y recorta también lo de al lado", (cual, texto, cuantas) => {
    irA(`/mi-pipeline?filtro=${cual}`);
    pintar(TODOS);
    const puesto = filtros().getAllByRole("button", { pressed: true });
    expect(puesto.map((b) => b.textContent)).toEqual([texto]);
    expect(filas()).toHaveLength(cuantas);
    expect(screen.queryByRole("complementary", { name: "Sin día fijado" })).toBeNull();
  });

  it("si lo único que cuenta está al lado, se enseña sin un vacío delante", () => {
    irA("/mi-pipeline?filtro=sin_paso");
    pintar([oferta(3), oferta(-10, { organo: "Metro", due_kind: "relicitacion", cuenta_en: ["sin_paso"] })]);
    expect(screen.getByRole("link", { name: "Metro" })).toBeInTheDocument();
    expect(filtro(/^Sin próxima acción/)).toHaveTextContent("Sin próxima acción1");
    expect(screen.queryByText(/Ya no queda nada/)).toBeNull();
  });

  it("si ya nadie cuenta en él, lo dice y deja verlo todo", () => {
    irA("/mi-pipeline?filtro=accion_vencida");
    pintar([oferta(5)]);
    expect(screen.getByText("Ya no queda nada en «acciones vencidas o de hoy»")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Ver todo" }));
    expect(window.location.search).toBe("");
    expect(bloque("Martes 5")).toBeInTheDocument();
  });

  it("un filtro que no existe no quita nada", () => {
    irA("/mi-pipeline?filtro=inventado");
    pintar([oferta(5)]);
    expect(filtro(/^Todo/)).toHaveAttribute("aria-pressed", "true");
    expect(bloque("Martes 5")).toBeInTheDocument();
  });
});

describe("Por días — lo que no es de un día", () => {
  it("los contratos, primero el que antes toca preparar; tres y el resto tras un botón", () => {
    // El que antes acaba es el que más tarda en volver a salir: admite prórrogas.
    pintar([
      contrato("Mayo", "2027-02-01", { due_date: "2027-05-01" }),
      contrato("Febrero", "2027-08-12", { due_date: "2027-02-12" }),
      contrato("Marzo", "2027-08-01", { due_date: "2027-03-01" }),
      contrato("Abril", "2027-08-01", { due_date: "2027-04-01" }),
    ]);
    const grupo = within(bloque("Contratos por renovar 4"));
    expect(grupo.getAllByRole("link").map((a) => a.textContent)).toEqual(["Febrero", "Marzo", "Abril"]);
    expect(grupo.getAllByRole("button", { name: "Preparar renovación" })).toHaveLength(3);
    fireEvent.click(grupo.getByRole("button", { name: "Ver 1 más" }));
    expect(grupo.getAllByRole("link")).toHaveLength(4);
  });

  it("una presentada espera; si ya se resolvió, pide el resultado", () => {
    pintar([presentada(), presentada({ expediente_cerrado: true, adjudicatario: "Indra", organo: "Metro" })]);
    const grupo = within(bloque("Presentadas, a la espera 2"));
    expect(grupo.getByText(/^Sin resultado todavía/)).toBeInTheDocument();
    expect(grupo.getAllByRole("button", { name: "Registrar resultado" })).toHaveLength(1);
    // No es una agenda vacía, aunque no haya ningún día con algo.
    expect(screen.queryByText("Nada en la agenda.")).toBeNull();
    expect(screen.getByText(/Lo que tienes no es de un día concreto/)).toBeInTheDocument();
  });
});

describe("Por días — el pie y el paso a la lista", () => {
  const ofertasDe = (n: number) => Array.from({ length: n }, () => oferta(null, { kind: "senal" }));

  it("cuenta lo que falta por triar y los contratos que aún no piden nada", () => {
    pintar([
      oferta(5),
      contrato("Lejano", "2029-01-01", { banda: "despues", due_kind: "fin_contrato" }),
      ...ofertasDe(3),
    ]);
    expect(pie().getByText("1 contrato tuyo aún no pide nada.")).toBeInTheDocument();
    expect(pie().getByRole("link", { name: "Todos tus contratos" })).toHaveAttribute(
      "href",
      "/oportunidades?vista=cartera",
    );
    fireEvent.click(pie().getByRole("button", { name: "Por triar 3" }));
    expect(window.location.search).toBe("?carril=triaje");
    expect(lista()).toBeInTheDocument();
  });

  it("sin reglas dice cómo llenarla, y el enlace viejo al triaje cae por días sin llevarse el foco", () => {
    irA("/mi-pipeline?carril=triaje");
    agendaState.data = undefined;
    agendaState.isPending = true;
    const { rerender } = render(<AgendaView />);
    agendaState.data = datos([oferta(5)], { reglas_activas: 0 });
    agendaState.isPending = false;
    rerender(<AgendaView />);
    expect(pie().queryByRole("button", { name: /Por triar/ })).toBeNull();
    expect(pie().getByRole("link", { name: "Crea tu primera regla" })).toHaveAttribute("href", "/mi-watchlist");
    expect(document.activeElement).toBe(document.body);
  });

  it("«Ver en lista» y «Ver por días» van y vuelven sin navegar, con el filtro y el foco", () => {
    irA("/mi-pipeline?mios=1&filtro=go_no_go");
    pintar([sinDecidir(5)]);
    const aLista = pie().getByRole("button", { name: "Ver en lista" });
    aLista.focus();
    fireEvent.click(aLista);
    expect(window.location.search).toBe("?mios=1&filtro=go_no_go&lista=1");
    expect(lista()).toBeInTheDocument();

    const aDias = screen.getByRole("button", { name: "Ver por días" });
    expect(document.activeElement).toBe(aDias);
    fireEvent.click(aDias);
    expect(window.location.search).toBe("?mios=1&filtro=go_no_go");
    expect(document.activeElement).toBe(dia(/^Hoy/));
    expect(router.push).not.toHaveBeenCalled();
  });

  it("a la lista no viaja un filtro que no entiende", () => {
    irA("/mi-pipeline?filtro=tareas");
    pintar([tarea(5, "Llamar")]);
    fireEvent.click(pie().getByRole("button", { name: "Ver en lista" }));
    expect(window.location.search).toBe("?lista=1");
  });

  it("las teclas de la lista no hacen nada aquí: no hay fila seleccionada", () => {
    pintar([tarea(0, "Llamar"), ...ofertasDe(1)]);
    for (const key of ["c", "s", "x", "Enter"]) fireEvent.keyDown(window, { key });
    expect(actualizarTarea).not.toHaveBeenCalled();
    expect(createPursuit).not.toHaveBeenCalled();
    expect(router.push).not.toHaveBeenCalled();
  });
});

describe("Por días — vacía, a medias o con error", () => {
  it("sin nada dice qué se verá aquí y por dónde empezar; un día de la tira lleva a ese aviso", () => {
    pintar([]);
    expect(screen.getByRole("heading", { level: 2 })).toHaveTextContent("Nada en la agenda. Empieza por el Radar.");
    expect(screen.getByRole("link", { name: "Buscar en el Radar" })).toHaveAttribute("href", "/radar");
    fireEvent.click(dia(/^Martes 5/));
    expect(document.activeElement).toHaveTextContent("Aquí verás qué toca cada día");
  });

  it("vacía por «Solo míos» o por el ámbito, lo dice: puede haber más", () => {
    irA("/mi-pipeline?mios=1");
    pintar([]);
    expect(screen.getByText("No llevas nada ahora mismo")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Ver todo" }));
    expect(window.location.search).toBe("");
  });

  it("con un ámbito puesto no afirma que no tengas nada", () => {
    ambito.tecnologias = ["sap"];
    pintar([]);
    expect(screen.getByText("Nada en este ámbito")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2 })).toHaveTextContent(
      "Nada con este filtro. Sin él puede haber más.",
    );
  });

  it("avisa si la agenda llega recortada", () => {
    pintar([oferta(5)], { pursuits_truncados: true });
    expect(screen.getByText(/Agenda parcial: hay más oportunidades que las listadas/)).toBeInTheDocument();
  });

  it("mientras carga no dice que no haya nada", () => {
    agendaState.isPending = true;
    agendaState.data = undefined;
    render(<AgendaView />);
    expect(screen.getByRole("status", { name: "Cargando la agenda" })).toBeInTheDocument();
    expect(screen.queryByText("Nada en la agenda.")).toBeNull();
  });

  it("con un error lo dice y deja reintentar", () => {
    agendaState.error = new Error("sin red");
    render(<AgendaView />);
    expect(screen.queryByRole("group", { name: "Los próximos 14 días" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(agendaState.refetch).toHaveBeenCalled();
  });
});
