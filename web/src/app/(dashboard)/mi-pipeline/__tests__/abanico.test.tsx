import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { PipelineAgenda, PipelineAgendaItem } from "@/hooks/use-pursuits";

/**
 * El abanico de días: qué tira se abre, qué dice cada una y que sus botones
 * llaman a las mismas mutaciones que la lista. El reparto en tiras está en
 * `abanico-tiras.test.ts`; lo que hace cada botón, en `agenda-view.test.tsx`.
 */

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

const { agendaState, actualizarTarea, moverMutate, createPursuit } = vi.hoisted(() => ({
  agendaState: {
    data: undefined as unknown,
    dataUpdatedAt: 0,
    isPending: false,
    error: null as unknown,
    refetch: vi.fn(),
  },
  actualizarTarea: vi.fn(),
  moverMutate: vi.fn(),
  createPursuit: vi.fn(),
}));

vi.mock("@/hooks/use-cartera", () => ({
  usePrepararRenovacion: () => ({ mutate: vi.fn(), isPending: false, error: null }),
  useFijarFechaFin: () => ({ mutate: vi.fn(), isPending: false }),
}));
vi.mock("@/hooks/use-organization", () => ({
  usePuedeEscribir: () => true,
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
  useActualizarTarea: () => ({ mutate: actualizarTarea, isPending: false }),
  tareaAbierta: () => true,
}));
vi.mock("@/lib/filters", () => ({ useFilters: () => ({ tecnologias: [], ccaas: [] }) }));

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

const tarea = (dias: number | null, texto: string, datos: Partial<PipelineAgendaItem> = {}) =>
  oferta(dias, { kind: "tarea", due_kind: "accion", tarea_id: ++siguiente, tarea_texto: texto, ...datos });

const porCerrar = () => oferta(-12, { banda: "plazo_pasado", cuenta_en: ["plazo_pasado"] });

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

const abanico = () => screen.getByRole("list", { name: "Días" });
const tiras = () => within(abanico()).getAllByRole("button", { expanded: undefined }).filter(esTira);
const esTira = (boton: HTMLElement) => boton.hasAttribute("aria-expanded") && boton.dataset.tira != null;
/** Lo que oye un lector de pantalla: sale del contenido, sin lo que solo se dibuja. */
function nombreDe(boton: HTMLElement): string {
  const copia = boton.cloneNode(true) as HTMLElement;
  copia.querySelectorAll('[aria-hidden="true"]').forEach((nodo) => nodo.remove());
  return copia.textContent!.trim();
}
const tira = (nombre: RegExp) => tiras().find((boton) => nombre.test(nombreDe(boton)))!;
const abierta = () => tiras().find((boton) => boton.getAttribute("aria-expanded") === "true")!;
const contenido = () => within(document.getElementById(abierta().getAttribute("aria-controls")!)!);

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-12-31T09:00:00Z") });
  agendaState.isPending = false;
  agendaState.dataUpdatedAt = 0;
  agendaState.error = null;
  irA("/mi-pipeline");
});
afterEach(() => {
  vi.useRealTimers();
  vi.clearAllMocks();
});

describe("Abanico — abrir una tira", () => {
  it("entra con el primer día que tiene algo, y pulsar otra la abre sin perder el foco", () => {
    pintar([oferta(-2), oferta(5), oferta(12)]);
    expect(abierta()).toHaveAccessibleName(/^Martes 5 de enero, en 5 días/);

    const doce = tira(/^Martes 12/);
    doce.focus();
    fireEvent.click(doce);
    expect(abierta()).toBe(doce);
    expect(document.activeElement).toBe(doce);
    expect(tiras().filter((boton) => boton.getAttribute("aria-expanded") === "true")).toHaveLength(1);
  });

  it("siempre hay una abierta: pulsarla no la cierra", () => {
    pintar([oferta(5)]);
    fireEvent.click(abierta());
    expect(abierta()).toHaveAccessibleName(/^Martes 5/);
    expect(abierta()).toHaveAttribute("aria-disabled", "true");
  });

  it("cada tira con algo es un botón que dice el día y lo que hay; un día vacío no lo es", () => {
    pintar([oferta(5, { organo: "Teruel" }), tarea(7, "Oferta económica")]);
    expect(tiras().map(nombreDe)).toEqual([
      "Hoy, jueves 31 de diciembre. Nada para hoy",
      // La abierta no repite lo que se lee justo debajo.
      "Martes 5 de enero, en 5 días",
      "Jueves 7 de enero, en 7 días. Oferta económica, tarea.",
    ]);
    expect(abanico().querySelectorAll("li")).toHaveLength(17);
  });

  it("una cerrada nombra tres y cuenta el resto", () => {
    pintar([oferta(5), ...["Una", "Dos", "Tres", "Cuatro", "Cinco"].map((texto) => tarea(7, texto))]);
    expect(nombreDe(tira(/^Jueves 7/))).toBe(
      "Jueves 7 de enero, en 7 días. Una, tarea. Dos, tarea. Tres, tarea. +2 más",
    );
  });

  it("las flechas van de tira en tira saltando los días vacíos; Inicio y Fin, a los extremos", () => {
    pintar([oferta(5), oferta(12)]);
    const [hoy, cinco, doce] = tiras();
    const tecla = (key: string) => fireEvent.keyDown(document.activeElement!, { key });
    hoy.focus();
    tecla("ArrowRight");
    expect(document.activeElement).toBe(cinco);
    tecla("End");
    expect(document.activeElement).toBe(doce);
    tecla("ArrowRight");
    expect(document.activeElement).toBe(doce);
    tecla("ArrowLeft");
    expect(document.activeElement).toBe(cinco);
    tecla("Home");
    expect(document.activeElement).toBe(hoy);
    expect(abierta()).toBe(cinco);
  });

  it("al resolver lo último de la tira abierta se abre la siguiente que toca, con el foco en ella", () => {
    const manana = tarea(1, "Llamar al órgano");
    const luego = oferta(9);
    const { llega } = pintar([manana, luego]);
    contenido().getByRole("button", { name: "Completar" }).focus();
    llega([luego]);
    expect(abierta()).toHaveAccessibleName(/^Sábado 9 de enero/);
    expect(document.activeElement).toBe(abierta());
  });

  it("retirar pasa por un diálogo: al cancelar, el foco vuelve a su botón; al confirmar, a la tira que se abre", async () => {
    const luego = oferta(9);
    const { llega } = pintar([porCerrar(), luego]);
    fireEvent.click(tira(/^Atrasado/));
    const boton = contenido().getByRole("button", { name: "No nos presentamos" });
    const dialogo = () => within(screen.getByRole("dialog"));

    boton.focus();
    fireEvent.click(boton);
    fireEvent.click(dialogo().getByRole("button", { name: "Cancelar" }));
    await waitFor(() => expect(document.activeElement).toBe(boton));

    fireEvent.click(boton);
    fireEvent.click(dialogo().getByRole("button", { name: "Se nos pasó" }));
    fireEvent.click(dialogo().getByRole("button", { name: "Retirar" }));
    llega([luego]);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await waitFor(() => expect(document.activeElement).toBe(abierta()));
    expect(abierta()).toHaveAccessibleName(/^Sábado 9 de enero/);
  });

  it("cancelar «Preparar renovación» devuelve el foco a su botón", async () => {
    pintar([contrato("Banco de España", "2027-02-12")]);
    fireEvent.click(barras()[0]);
    const boton = cinta().getByRole("button", { name: "Preparar renovación" });
    boton.focus();
    fireEvent.click(boton);
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Cerrar" }));
    await waitFor(() => expect(document.activeElement).toBe(boton));
  });

  it("con la pestaña abierta de un día para otro, cambiar de ámbito no devuelve las tiras a ayer", () => {
    const de = (momento: string) => new Date(momento).getTime();
    agendaState.dataUpdatedAt = de("2026-12-31T09:00:00Z");
    const { llega } = pintar([oferta(0)]);
    expect(abierta()).toHaveAccessibleName("Hoy, jueves 31 de diciembre");
    agendaState.dataUpdatedAt = de("2027-01-01T09:00:00Z");
    llega([oferta(0)]);
    // Con otra clave, React Query enseña la respuesta anterior y dice que llegó en el instante 0.
    agendaState.dataUpdatedAt = 0;
    llega([oferta(0)]);
    expect(abierta()).toHaveAccessibleName("Hoy, viernes 1 de enero");
  });
});

describe("Abanico — la tira abierta", () => {
  it("doce cosas un día: las cuenta, tres enteras y nueve en fila, que al pulsarlas se abren", () => {
    pintar(Array.from({ length: 12 }, (_, n) => tarea(5, `Tarea ${n + 1}`)));
    expect(contenido().getByText("12 cosas este día")).toBeInTheDocument();
    expect(contenido().getAllByRole("button", { name: "Completar" })).toHaveLength(3);

    fireEvent.click(contenido().getByRole("button", { name: /Tarea 7/ }));
    expect(contenido().getAllByRole("button", { name: "Completar" })).toHaveLength(4);
    expect(document.activeElement).toBe(contenido().getByRole("link", { name: "Tarea 7" }));
  });

  it("con todos los días ocupados, el nombre accesible dice lo que un rótulo ya no puede", () => {
    pintar(Array.from({ length: 15 }, (_, n) => oferta(n + 1, { organo: `Órgano de prueba ${n + 1}` })));
    expect(tira(/^Viernes 15 .*Órgano de prueba 15/)).toBeInTheDocument();
    expect(tiras()).toHaveLength(16);
  });

  it("solo por cerrar: entra en Atrasado y «Retirar las 14» las pide todas", () => {
    pintar(Array.from({ length: 14 }, porCerrar));
    expect(abierta()).toHaveAccessibleName(/^Atrasado/);
    fireEvent.click(contenido().getByRole("button", { name: "Retirar las 14" }));
    expect(within(screen.getByRole("dialog")).getAllByRole("checkbox").length).toBeGreaterThanOrEqual(14);
  });

  it("con una sola por cerrar no se ofrece retirarlas juntas", () => {
    pintar([porCerrar()]);
    expect(contenido().queryByRole("button", { name: /Retirar las/ })).toBeNull();
    expect(contenido().getByRole("button", { name: "No nos presentamos" })).toBeInTheDocument();
  });

  it("la tarea del mismo día va dentro de la ficha de su oferta, con su propio botón", () => {
    const suya = oferta(5);
    pintar([suya, tarea(5, "Subir la oferta", { pursuit_id: suya.pursuit_id })]);
    const fichas = contenido().getAllByRole("article");
    expect(fichas).toHaveLength(1);
    fireEvent.click(within(fichas[0]).getByRole("button", { name: "Completar" }));
    expect(actualizarTarea).toHaveBeenCalledWith(
      expect.objectContaining({ pursuitId: suya.pursuit_id, estado: "hecha" }),
      expect.anything(),
    );
  });

  it("lo que cuelga de una oferta se anuncia también donde no cabe: en su fila y en la tira cerrada", () => {
    const ofertas = Array.from({ length: 4 }, (_, n) =>
      oferta(5, { titulo: `SOC ${n + 1}`, organo: `Teruel ${n + 1}` }),
    );
    pintar([...ofertas, ...ofertas.map(({ pursuit_id }, n) => tarea(5, `Firmar ${n + 1}`, { pursuit_id })), oferta(9)]);
    expect(contenido().getByText("8 cosas este día")).toBeInTheDocument();
    expect(contenido().getByRole("button", { name: /SOC 4/ })).toHaveTextContent("SOC 4+1 tarea o plazo");

    fireEvent.click(tira(/^Sábado 9/));
    expect(nombreDe(tira(/^Martes 5/))).toContain("Teruel 1, oferta +1 tarea o plazo. ");
  });

  it("el hover aclara Atrasado en vez de teñirlo: con más rojo debajo, el texto no se lee", () => {
    pintar([oferta(-2), oferta(5)]);
    expect(tira(/^Atrasado/)).not.toHaveClass("hover:bg-current/6");
  });

  it("la ficha dice en qué fase está y que falta decidir, y enlaza a la oportunidad", () => {
    const uno = oferta(5, { status: "identified", decision: "pending", cuenta_en: ["go_no_go"], titulo: "SOC" });
    pintar([uno]);
    const ficha = within(contenido().getByRole("article"));
    expect(ficha.getByRole("link", { name: "SOC" })).toHaveAttribute("href", `/oportunidades/${uno.pursuit_id}`);
    expect(ficha.getByText("Identificada")).toBeInTheDocument();
    expect(ficha.getByText("Sin decidir")).toBeInTheDocument();
    expect(ficha.getByRole("button", { name: "Decidir" })).toBeInTheDocument();
  });

  it("un solo botón sólido por tira: el de la primera ficha", () => {
    pintar([oferta(5), oferta(5), oferta(5)]);
    const solidos = contenido()
      .getAllByRole("button", { name: "Abrir ficha" })
      .filter((boton) => boton.className.includes("bg-primary "));
    expect(solidos).toHaveLength(1);
  });
});

/** Un contrato propio con la ventana de relicitación abierta; acaba en `fin`. */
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

/** La oportunidad que anticipa la renovación de un contrato de otro. */
const anticipada = (organo: string, datos: Partial<PipelineAgendaItem> = {}) =>
  oferta(-10, {
    due_kind: "relicitacion",
    banda: "mes",
    organo,
    fecha_fin_efectiva: "2027-03-01",
    status: "identified",
    ...datos,
  });

const cinta = () => within(screen.getByRole("region", { name: "Contratos por renovar" }));
const barras = () => cinta().getAllByRole("button", { name: /acaba el/ });

describe("Abanico — la cinta de contratos por renovar", () => {
  const CINCO = [
    contrato("Mayo", "2027-05-01"),
    contrato("Febrero", "2027-02-12"),
    contrato("Marzo", "2027-03-01"),
    contrato("Junio", "2027-06-01"),
    contrato("Abril", "2027-04-01"),
  ];

  it("enseña los tres que antes acaban y «2 más» despliega el resto", () => {
    pintar(CINCO);
    expect(barras().map((barra) => barra.textContent)).toEqual([
      "Febrero acaba el 12 de febrero",
      "Marzo acaba el 1 de marzo",
      "Abril acaba el 1 de abril",
    ]);
    fireEvent.click(cinta().getByRole("button", { name: "2 más" }));
    expect(barras()).toHaveLength(5);
  });

  it("pulsar uno enseña su ficha con «Preparar renovación», y otra vez la recoge", () => {
    pintar([contrato("Banco de España", "2027-02-12")]);
    expect(cinta().queryByRole("article")).toBeNull();
    fireEvent.click(barras()[0]);
    expect(barras()[0]).toHaveAttribute("aria-expanded", "true");
    expect(within(cinta().getByRole("article")).getByRole("button", { name: "Preparar renovación" })).toBeVisible();
    fireEvent.click(barras()[0]);
    expect(cinta().queryByRole("article")).toBeNull();
  });

  it("la ficha dice desde cuándo está abierta la ventana, o cuándo se abre", () => {
    pintar([
      contrato("Banco de España", "2027-02-12", { dias_restantes: -60 }),
      contrato("Metro", "2027-07-19", { dias_restantes: 20, due_date: "2027-01-20" }),
    ]);
    fireEvent.click(barras()[0]);
    expect(cinta().getByText("ventana abierta hace 60 días")).toBeInTheDocument();
    fireEvent.click(barras()[1]);
    expect(cinta().getByText("ventana desde el mié 20 ene")).toBeInTheDocument();
  });

  it("sin contratos por renovar no hay cinta", () => {
    pintar([oferta(5)]);
    expect(screen.queryByRole("region", { name: "Contratos por renovar" })).toBeNull();
  });
});

describe("Abanico — con un contador puesto", () => {
  const TODOS = [
    tarea(-1, "Certificado", { cuenta_en: ["accion_vencida"] }),
    porCerrar(),
    oferta(3, { cuenta_en: ["plazo_semana"] }),
    oferta(6, { decision: "pending", cuenta_en: ["plazo_semana", "go_no_go"] }),
    oferta(20, { cuenta_en: ["sin_paso"] }),
    anticipada("Metro", { decision: "pending", cuenta_en: ["go_no_go", "sin_paso"] }),
  ];

  it.each([
    ["plazo_semana", 2, /^Domingo 3/],
    ["accion_vencida", 1, /^Atrasado/],
    ["go_no_go", 2, /^Miércoles 6/],
    ["sin_paso", 2, /^Del 16 al 30/],
    ["plazo_pasado", 1, /^Atrasado/],
  ] as const)("%s: abre la primera tira que lo tiene y lo encendido suma su número", (filtro, total, entrada) => {
    irA(`/mi-pipeline?filtro=${filtro}`);
    pintar(TODOS, { contadores: { ...CERO, [filtro]: total } });
    expect(abierta()).toHaveAccessibleName(entrada);

    const enTiras = tiras()
      .map((boton) => Number(/: (\d+) de \d+/.exec(nombreDe(boton))?.[1] ?? 0))
      .reduce((suma, n) => suma + n, 0);
    // Una barra que cuenta termina diciendo en qué contador está: «…, por decidir».
    const enCinta = barras().filter((barra) => barra.textContent?.includes(", ")).length;
    expect(enTiras + enCinta).toBe(total);
  });

  it("si solo lo cumple una renovación, su barra de la cinta sale abierta", () => {
    irA("/mi-pipeline?filtro=sin_paso");
    pintar([oferta(5), anticipada("Metro", { cuenta_en: ["sin_paso"] })]);
    expect(within(cinta().getByRole("article")).getByRole("button", { name: "Apuntar acción" })).toBeInTheDocument();
  });

  it("si ya nadie cuenta en él, lo dice y el abanico se queda encendido, con su acción", () => {
    irA("/mi-pipeline?filtro=go_no_go");
    pintar([oferta(5), oferta(9, { organo: "Teruel" })]);
    expect(screen.getByText("Nada en «por decidir».")).toBeInTheDocument();
    expect(contenido().getByRole("button", { name: "Abrir ficha" })).toBeInTheDocument();
    expect(nombreDe(tira(/^Sábado 9/))).toBe("Sábado 9 de enero, en 9 días. Teruel, oferta.");

    fireEvent.click(screen.getByRole("button", { name: "Quitar el filtro" }));
    expect(window.location.search).toBe("");
    expect(screen.queryByText("Nada en «por decidir».")).toBeNull();
  });

  it("un filtro que no existe no enciende nada", () => {
    irA("/mi-pipeline?filtro=inventado");
    pintar([oferta(5)]);
    expect(abierta()).toHaveAccessibleName("Martes 5 de enero, en 5 días");
  });

  it("los contadores se leen como frases, en singular cuando toca", () => {
    pintar([oferta(5)], {
      contadores: { ...CERO, plazo_semana: 2, plazo_semana_importe_eur: 132_800, accion_vencida: 1, go_no_go: 1 },
    });
    const grupo = within(screen.getByRole("group", { name: "Filtrar compromisos" }));
    // El espacio de «132,8 mil €» no se parte: se compara como uno normal.
    expect(grupo.getAllByRole("button").map((boton) => boton.textContent?.replace(/\s/g, " "))).toEqual([
      "2 por presentar en 7 días 132,8 mil €",
      "1 acción vencida o de hoy",
      "1 por decidir",
    ]);
  });
});

const ofertasDe = (n: number) => Array.from({ length: n }, () => oferta(null, { kind: "senal", due_kind: "plazo" }));

describe("Abanico — el pie y el paso a la lista", () => {
  const pie = () => within(document.querySelector('[data-slot="abanico-pie"]') as HTMLElement);
  const lista = () => document.querySelector('[data-slot="agenda-filas"]');

  it("nombra las marcas que se ven, y cuenta lo que falta por triar", () => {
    pintar([oferta(5), tarea(6, "Llamar"), ...ofertasDe(3)]);
    expect(
      pie()
        .getAllByRole("listitem")
        .map((una) => una.textContent),
    ).toEqual(["Oferta", "Tarea o plazo"]);
    expect(pie().getByRole("link", { name: "Todos tus contratos" })).toHaveAttribute(
      "href",
      "/oportunidades?vista=cartera",
    );
    fireEvent.click(pie().getByRole("button", { name: "Por triar 3" }));
    expect(window.location.search).toBe("?carril=triaje");
    expect(lista()).toBeInTheDocument();
  });

  it("sin reglas, en vez de «Por triar» dice cómo llenarla, y el enlace viejo al triaje cae en el abanico", () => {
    irA("/mi-pipeline?carril=triaje");
    pintar([oferta(5)], { reglas_activas: 0 });
    expect(abanico()).toBeInTheDocument();
    expect(pie().queryByRole("button", { name: /Por triar/ })).toBeNull();
    expect(pie().getByRole("link", { name: "Crea tu primera regla" })).toHaveAttribute("href", "/mi-watchlist");
  });

  it("ese enlace viejo cambia de vista al llegar los datos, y no se lleva el foco: nadie ha pulsado nada", () => {
    irA("/mi-pipeline?carril=triaje");
    agendaState.data = undefined;
    agendaState.isPending = true;
    const { rerender } = render(<AgendaView />);
    expect(lista()).toBeInTheDocument();
    agendaState.data = datos([oferta(5)], { reglas_activas: 0 });
    agendaState.isPending = false;
    rerender(<AgendaView />);
    expect(abanico()).toBeInTheDocument();
    expect(document.activeElement).toBe(document.body);
  });

  it("«Ver en lista» y «Ver por días» van y vuelven sin navegar, con el filtro y el foco", () => {
    irA("/mi-pipeline?mios=1&filtro=go_no_go");
    pintar([oferta(5, { decision: "pending", cuenta_en: ["go_no_go"] })]);
    const aLista = pie().getByRole("button", { name: "Ver en lista" });
    aLista.focus();
    fireEvent.click(aLista);
    expect(window.location.search).toBe("?mios=1&filtro=go_no_go&lista=1");
    expect(lista()).toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "Días" })).toBeNull();

    const aDias = screen.getByRole("button", { name: "Ver por días" });
    expect(document.activeElement).toBe(aDias);
    fireEvent.click(aDias);
    expect(window.location.search).toBe("?mios=1&filtro=go_no_go");
    expect(document.activeElement).toBe(abierta());
    expect(router.push).not.toHaveBeenCalled();
    expect(router.replace).not.toHaveBeenCalled();
  });

  it("las teclas de la lista no hacen nada en el abanico: no hay fila seleccionada", () => {
    pintar([tarea(0, "Llamar"), ...ofertasDe(1)]);
    for (const key of ["c", "s", "x", "Enter"]) fireEvent.keyDown(window, { key });
    expect(actualizarTarea).not.toHaveBeenCalled();
    expect(createPursuit).not.toHaveBeenCalled();
    expect(router.push).not.toHaveBeenCalled();
  });

  it("dice cuántos contratos tuyos aún no piden nada", () => {
    pintar([oferta(5), contrato("Lejano", "2029-01-01", { banda: "despues", due_kind: "fin_contrato" })]);
    expect(pie().getByText("1 contrato tuyo aún no pide nada.")).toBeInTheDocument();
  });

  it("avisa si la agenda llega recortada", () => {
    pintar([oferta(5)], { pursuits_truncados: true });
    expect(screen.getByText(/Agenda parcial: hay más oportunidades que las listadas/)).toBeInTheDocument();
  });

  it("con un error no pinta un abanico vacío: lo dice y deja reintentar", () => {
    agendaState.error = new Error("sin red");
    render(<AgendaView />);
    expect(screen.queryByRole("list", { name: "Días" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(agendaState.refetch).toHaveBeenCalled();
  });
});

describe("Abanico — sin nada que abrir", () => {
  it("sin nada: Hoy abierto y el camino al Radar", () => {
    pintar([]);
    expect(abierta()).toHaveAccessibleName("Hoy, jueves 31 de diciembre");
    fireEvent.click(contenido().getByRole("button", { name: "Abrir el Radar" }));
    expect(router.push).toHaveBeenCalledWith("/radar");
  });

  it("Hoy vacío con algo más adelante dice qué es lo siguiente, y pulsarlo lo abre", () => {
    pintar([oferta(5)]);
    fireEvent.click(tira(/^Hoy/));
    expect(contenido().getByText("Nada para hoy.")).toBeInTheDocument();
    expect(contenido().queryByRole("button", { name: "Abrir el Radar" })).toBeNull();
    fireEvent.click(contenido().getByRole("button", { name: "Lo siguiente, el martes 5" }));
    expect(abierta()).toHaveAccessibleName(/^Martes 5/);
  });

  it("mientras carga pinta las diecisiete tiras con Hoy abierto, sin decir que no hay nada", () => {
    agendaState.isPending = true;
    agendaState.data = undefined;
    render(<AgendaView />);
    expect(abanico().querySelectorAll("li")).toHaveLength(17);
    expect(screen.queryByText("Nada para hoy.")).toBeNull();
    expect(abierta()).toHaveAccessibleName("Hoy, jueves 31 de diciembre");
  });
});
