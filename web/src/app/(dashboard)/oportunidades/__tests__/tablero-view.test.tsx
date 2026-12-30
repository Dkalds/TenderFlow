/**
 * CU-28 — el tablero filtra en servidor y dice de qué universo habla.
 *
 * La API va doblada en `fetch` y los hooks son los de verdad: lo que se fija es
 * qué parámetros salen hacia `GET /pursuits` y qué dice la pantalla con lo que
 * vuelve, no cómo filtraría el navegador (ya no filtra).
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import { TooltipProvider } from "@/components/ui/tooltip";
import { callMethod, callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";
import type { Pursuit } from "@/hooks/use-pursuits";
import { toast } from "@/lib/toast";
import { crearQueryClientDePrueba } from "@/test/query-client";
import { DialogoCierreTablero } from "../_components/dialogo-cierre";
import TableroView from "../_components/tablero-view";
import { useTablero } from "../_hooks/use-tablero";
import { FILTROS_VACIOS, SIN_RESPONSABLE, TOPE_TABLERO, type FiltrosTablero } from "../_lib/filtros-tablero";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() } }));
vi.mock("@/hooks/use-organization", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/hooks/use-organization")>();
  return { ...actual, useActiveOrganizationId: () => 7 };
});

function oportunidad(id: number, titulo: string) {
  return {
    id,
    organization_id: 7,
    licitacion_id: `EXP-${id}`,
    tender_title: titulo,
    tender_deadline: "2026-10-15T10:00:00Z",
    responsible_user_id: 5,
    responsible_name: "Ana Ruiz",
    status: "identified",
    decision: "pending",
    decision_reason: null,
    offer_price_eur: null,
    outcome: "pending",
    awarded_amount_eur: null,
    outcome_reason: null,
    identified_at: "2026-09-30T10:00:00Z",
    decision_at: null,
    submitted_at: null,
    closed_at: null,
    created_at: "2026-09-30T10:00:00Z",
    updated_at: "2026-09-30T10:00:00Z",
    version: 1,
    comments_count: 0,
  };
}

function servir(listado: { items: unknown[]; total: number }, alMover?: () => Promise<Response>) {
  const fetchMock = vi.fn((...call: unknown[]) => {
    const url = callUrl(call);
    if (alMover && callMethod(call) === "PATCH") return alMover();
    if (url.startsWith("/api/v1/pursuits/metrics")) {
      return Promise.resolve(
        jsonResponse({
          organization_id: 7,
          pipeline_value_eur: 0,
          pipeline_sin_importe: 0,
          prevision_trimestral: {},
          pursuits_won: 0,
          awarded_amount_eur: 0,
          oportunidades_por_estado: [{ estado: "identified", n: 9, importe_eur: 4_000_000, sin_importe: 0 }],
        }),
      );
    }
    if (url.startsWith("/api/v1/pursuits"))
      return Promise.resolve(jsonResponse({ organization_id: 7, limit: 200, offset: 0, ...listado }));
    if (url.startsWith("/api/v1/etiquetas/por-objeto")) return Promise.resolve(jsonResponse({ por_objeto: {} }));
    return Promise.resolve(jsonResponse([]));
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function peticionesDelListado(fetchMock: ReturnType<typeof servir>): URLSearchParams[] {
  return fetchMock.mock.calls
    .filter((call) => callMethod(call) === "GET" && /^\/api\/v1\/pursuits(\?|$)/.test(callUrl(call)))
    .map((call) => new URL(callUrl(call), "http://x").searchParams);
}

function patches(fetchMock: ReturnType<typeof servir>) {
  return fetchMock.mock.calls.filter((call) => callMethod(call) === "PATCH");
}

/** Arrastra una tarjeta a una fase; `aceptada` es si la fase la deja soltar. */
async function arrastrar(titulo: string, fase: string) {
  const dataTransfer = { setData: vi.fn(), effectAllowed: "" };
  fireEvent.dragStart((await screen.findByText(titulo)).closest("article")!, { dataTransfer });
  const zona = screen.getByRole("region", { name: fase }).lastElementChild!;
  // `fireEvent` devuelve `false` cuando el manejador llama a `preventDefault`.
  const aceptada = !fireEvent.dragOver(zona, { dataTransfer });
  fireEvent.drop(zona, { dataTransfer });
  return { aceptada };
}

function montar(filtros: FiltrosTablero, onLimpiar = vi.fn(), onCambiar = vi.fn()) {
  const client = crearQueryClientDePrueba();
  render(
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <TableroView filtros={filtros} onCambiar={onCambiar} onLimpiar={onLimpiar} />
      </TooltipProvider>
    </QueryClientProvider>,
  );
  return onLimpiar;
}

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
});

describe("TableroView", () => {
  it("pide los filtros al servidor en vez de filtrar la página en el navegador", async () => {
    const fetchMock = servir({ items: [oportunidad(1, "Soporte SAP de nóminas")], total: 1 });
    montar({ q: "nóminas", etiqueta: "4", responsable: "5", plazo: "7d", accion: "vencida" });

    await waitFor(() => expect(peticionesDelListado(fetchMock).length).toBeGreaterThan(0));
    const params = peticionesDelListado(fetchMock).at(-1)!;
    expect(params.get("q")).toBe("nóminas");
    expect(params.get("etiqueta")).toBe("4");
    expect(params.get("responsible_user_id")).toBe("5");
    expect(params.get("plazo")).toBe("7d");
    expect(params.get("accion")).toBe("vencida");
    expect(params.get("limit")).toBe(String(TOPE_TABLERO));
    expect(params.get("organization_id")).toBe("7");
  });

  it("«sin responsable» se pide como tal, no como un usuario", async () => {
    const fetchMock = servir({ items: [oportunidad(1, "Soporte SAP")], total: 1 });
    montar({ ...FILTROS_VACIOS, responsable: SIN_RESPONSABLE });

    await waitFor(() => expect(peticionesDelListado(fetchMock).length).toBeGreaterThan(0));
    const params = peticionesDelListado(fetchMock).at(-1)!;
    expect(params.get("sin_responsable")).toBe("true");
    expect(params.has("responsible_user_id")).toBe(false);
  });

  it("con filtros dice cuántas casan, que la tira es de toda la organización y qué cuenta el plazo", async () => {
    servir({ items: [oportunidad(1, "Soporte SAP de nóminas")], total: 1 });
    montar({ ...FILTROS_VACIOS, plazo: "vencido" });

    expect(
      await screen.findByText(
        "1 oportunidad casa con los filtros; la tira de arriba es de toda la organización. El plazo solo cuenta las abiertas sin presentar.",
      ),
    ).toBeInTheDocument();
  });

  it("el importe de la fase es el de toda la organización: con filtros no se pinta", async () => {
    servir({ items: [oportunidad(1, "Soporte SAP")], total: 1 });
    montar(FILTROS_VACIOS);
    expect((await screen.findByText(/en licitación/)).parentElement).toHaveTextContent(/^4.*en licitación$/);
    cleanup();

    montar({ ...FILTROS_VACIOS, q: "SAP" });
    await screen.findByText(/casa con los filtros/);
    expect(screen.queryByText(/en licitación/)).not.toBeInTheDocument();
  });

  it("si el conjunto no cabe, lo dice en vez de presentar las que caben como todas", async () => {
    servir({ items: [oportunidad(1, "Uno"), oportunidad(2, "Dos")], total: 340 });
    montar(FILTROS_VACIOS);

    expect(await screen.findByText(/Hay 340 oportunidades\./)).toBeInTheDocument();
    expect(screen.getByText(/Se ven las 2 con actividad más reciente/)).toBeInTheDocument();
  });

  it("sin filtros ni recorte no añade ningún aviso", async () => {
    servir({ items: [oportunidad(1, "Uno")], total: 1 });
    montar(FILTROS_VACIOS);

    await screen.findAllByText("Uno");
    expect(screen.queryByText(/casan? con los filtros|Hay \d+ oportunidades/)).not.toBeInTheDocument();
  });

  it("un filtro sin resultados ofrece quitarlo; sin filtros, el vacío de siempre", async () => {
    servir({ items: [], total: 0 });
    const onLimpiar = montar({ ...FILTROS_VACIOS, q: "zzz" });

    fireEvent.click(await screen.findByRole("button", { name: "Quitar filtros" }));
    expect(onLimpiar).toHaveBeenCalledTimes(1);
    expect(screen.queryByText("Todavía no hay oportunidades")).not.toBeInTheDocument();
  });

  it("cada fase va por plazo, lo que no tiene fecha al final, y no por el orden en que llega", async () => {
    servir({
      items: [
        { ...oportunidad(1, "Sin fecha A"), tender_deadline: null },
        { ...oportunidad(2, "Vence tarde"), tender_deadline: "2026-12-01T10:00:00Z" },
        { ...oportunidad(3, "Sin fecha B"), tender_deadline: null },
        oportunidad(4, "Vence antes"),
      ],
      total: 4,
    });
    montar(FILTROS_VACIOS);

    await screen.findByText("Vence antes");
    const titulos = within(screen.getByRole("region", { name: "Identificada" })).getAllByRole("link");
    expect(titulos.map((enlace) => enlace.textContent)).toEqual([
      "Vence antes",
      "Vence tarde",
      "Sin fecha A",
      "Sin fecha B",
    ]);
  });

  it("«Cerradas» empieza plegada con su recuento; al desplegarla y plegarla, el foco no se pierde", async () => {
    servir({
      items: [oportunidad(1, "Abierta"), { ...oportunidad(2, "Terminada"), status: "won", outcome: "won" }],
      total: 2,
    });
    montar(FILTROS_VACIOS);

    const carril = await screen.findByRole("button", { name: "Cerradas, 1" });
    expect(carril).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByRole("region", { name: "Cerradas" })).toHaveClass("md:hidden");

    fireEvent.click(carril);
    const plegar = screen.getByRole("button", { name: "Plegar Cerradas" });
    expect(screen.getByRole("region", { name: "Cerradas" })).not.toHaveClass("md:hidden");
    await waitFor(() => expect(plegar).toHaveFocus());

    fireEvent.click(plegar);
    await waitFor(() => expect(screen.getByRole("button", { name: "Cerradas, 1" })).toHaveFocus());
  });

  it("soltar una tarjeta en el carril plegado pregunta el resultado", async () => {
    servir({ items: [oportunidad(1, "Abierta")], total: 1 });
    montar(FILTROS_VACIOS);

    const tarjeta = (await screen.findByText("Abierta")).closest("article")!;
    const dataTransfer = { setData: vi.fn(), effectAllowed: "" };
    fireEvent.dragStart(tarjeta, { dataTransfer });
    const carril = screen.getByRole("button", { name: "Cerradas, 0" });
    fireEvent.dragOver(carril, { dataTransfer });
    fireEvent.drop(carril, { dataTransfer });

    expect(await screen.findByRole("dialog")).toBeInTheDocument();
  });

  it("soltar una tarjeta en la fase siguiente manda el estado con la versión que se veía", async () => {
    const fetchMock = servir({ items: [oportunidad(1, "Abierta")], total: 1 }, () =>
      Promise.resolve(jsonResponse({ ...oportunidad(1, "Abierta"), status: "qualifying", version: 2 })),
    );
    montar(FILTROS_VACIOS);
    await arrastrar("Abierta", "En cualificación");

    await waitFor(() => expect(patches(fetchMock)).toHaveLength(1));
    expect(callUrl(patches(fetchMock)[0])).toBe("/api/v1/pursuits/1?organization_id=7");
    expect(JSON.parse((patches(fetchMock)[0][1] as RequestInit).body as string)).toEqual({
      status: "qualifying",
      expected_version: 1,
    });
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("«Abierta» pasa a En cualificación"));
  });

  it("si otra persona la movió antes, la tarjeta vuelve a su fase y se dice por qué", async () => {
    let responder: (respuesta: Response) => void = () => {};
    servir({ items: [oportunidad(1, "Abierta")], total: 1 }, () => new Promise((resolve) => (responder = resolve)));
    montar(FILTROS_VACIOS);
    await arrastrar("Abierta", "En cualificación");

    // Se pinta en su fase nueva sin esperar al servidor…
    const fase = (nombre: string) => within(screen.getByRole("region", { name: nombre }));
    expect(await fase("En cualificación").findByText("Abierta")).toBeInTheDocument();

    // …y el 409 la devuelve.
    responder(jsonResponse({ detail: "version conflict" }, 409));
    expect(await fase("Identificada").findByText("Abierta")).toBeInTheDocument();
    expect(fase("En cualificación").queryByText("Abierta")).not.toBeInTheDocument();
    expect(toast.error).toHaveBeenCalledWith(
      "No se pudo mover la oportunidad",
      expect.objectContaining({ description: expect.stringContaining("Alguien del equipo la movió") }),
    );
    expect(toast.success).not.toHaveBeenCalled();
  });

  it("una fase a la que el flujo no deja saltar no acepta la tarjeta", async () => {
    const fetchMock = servir({ items: [oportunidad(1, "Abierta")], total: 1 });
    montar(FILTROS_VACIOS);
    // Sin `preventDefault` en el `dragover` el navegador no llega a soltar.
    expect(await arrastrar("Abierta", "Presentada")).toEqual({ aceptada: false });

    expect(within(screen.getByRole("region", { name: "Identificada" })).getByText("Abierta")).toBeInTheDocument();
    expect(patches(fetchMock)).toHaveLength(0);
  });

  it("el movimiento prohibido que llegue al hook se explica y no se envía", async () => {
    const fetchMock = servir({ items: [], total: 0 });
    const client = crearQueryClientDePrueba();
    const { result } = renderHook(() => useTablero(), {
      wrapper: ({ children }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>,
    });

    // Con espera: la mutación llama a `fetch` después, y sin ella el recuento de abajo siempre da cero.
    await act(async () => result.current.moverA(oportunidad(1, "Abierta") as unknown as Pursuit, "submitted"));

    expect(toast.warning).toHaveBeenCalledWith("«Abierta» no puede pasar a Presentada", {
      description: "Desde «Identificada» solo se avanza a «En cualificación» o se retira.",
    });
    expect(patches(fetchMock)).toHaveLength(0);
  });

  it("en móvil se ve una fase cada vez, y arranca en la primera que tiene algo", async () => {
    servir({ items: [{ ...oportunidad(1, "En marcha"), status: "preparing" }], total: 1 });
    montar(FILTROS_VACIOS);

    const fases = within(await screen.findByRole("group", { name: "Fase" }));
    const preparando = await fases.findByRole("button", { name: "Preparando oferta 1" });
    expect(preparando).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("region", { name: "Preparando oferta" })).not.toHaveClass("max-md:hidden");
    expect(screen.getByRole("region", { name: "Identificada" })).toHaveClass("max-md:hidden");

    fireEvent.click(fases.getByRole("button", { name: "Identificada 0" }));
    expect(preparando).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByRole("region", { name: "Identificada" })).not.toHaveClass("max-md:hidden");
  });

  it("en móvil los filtros se abren con su botón y escriben en los mismos filtros", async () => {
    servir({ items: [oportunidad(1, "Uno")], total: 1 });
    const onCambiar = vi.fn();
    montar(FILTROS_VACIOS, vi.fn(), onCambiar);

    const boton = await screen.findByRole("button", { name: "Filtros" });
    expect(screen.queryByRole("textbox", { name: "Buscar oportunidad" })).not.toBeInTheDocument();
    fireEvent.click(boton);
    expect(boton).toHaveAttribute("aria-expanded", "true");
    fireEvent.change(screen.getByRole("textbox", { name: "Buscar oportunidad" }), { target: { value: "SAP" } });
    expect(onCambiar).toHaveBeenCalledWith({ q: "SAP" });
  });

  it("borrar una búsqueda sin resultados no cierra los filtros ni anuncia un tablero vacío", async () => {
    servir({ items: [], total: 0 });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const pantalla = (q: string) => (
      <QueryClientProvider client={client}>
        <TooltipProvider>
          <TableroView filtros={{ ...FILTROS_VACIOS, q }} onCambiar={vi.fn()} onLimpiar={vi.fn()} />
        </TooltipProvider>
      </QueryClientProvider>
    );
    const { rerender } = render(pantalla("zzz"));
    await screen.findByText("Ninguna oportunidad con estos filtros");
    fireEvent.click(screen.getByRole("button", { name: "Filtros activos" }));
    const buscador = screen.getByRole("textbox", { name: "Buscar oportunidad" });

    rerender(pantalla(""));
    expect(buscador).toBeInTheDocument();
    expect(screen.queryByText("Todavía no hay oportunidades")).not.toBeInTheDocument();
  });

  it("si el listado falla, en móvil los filtros siguen a mano", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() => Promise.reject(new Error("sin red"))),
    );
    montar({ ...FILTROS_VACIOS, plazo: "7d" });

    await screen.findByText("No se pudieron cargar las oportunidades");
    expect(screen.getByRole("button", { name: "Filtros activos" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Identificada 0" })).not.toBeInTheDocument();
  });

  it("si lo único que hay está cerrado, «Cerradas» se abre sola", async () => {
    servir({ items: [{ ...oportunidad(1, "Perdida hace tiempo"), status: "lost", outcome: "lost" }], total: 1 });
    montar({ ...FILTROS_VACIOS, q: "tiempo" });

    await screen.findByText("Perdida hace tiempo");
    expect(screen.getByRole("region", { name: "Cerradas" })).not.toHaveClass("md:hidden");
  });
});

describe("DialogoCierreTablero", () => {
  const fila = {
    ...oportunidad(9, "Gestión documental"),
    status: "submitted",
    submitted_at: "2026-05-04T10:00:00Z",
  } as unknown as Pursuit;

  function abrir(detalle: () => Promise<Response>) {
    vi.stubGlobal("fetch", vi.fn(detalle));
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <DialogoCierreTablero pursuit={fila} onCancelar={vi.fn()} onConfirmar={vi.fn()} />
      </QueryClientProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: "Ganada" }));
    fireEvent.change(screen.getByLabelText("Importe adjudicado (€)"), { target: { value: "1000" } });
  }

  it("la fila del listado no trae la adjudicación: la busca y propone su fecha", async () => {
    abrir(() => Promise.resolve(jsonResponse({ ...fila, adjudicacion: { fecha_adjudicacion: "2026-06-15" } })));
    // Hasta saberlo no se confirma con la fecha de hoy.
    expect(screen.getByRole("button", { name: "Confirmar cierre" })).toBeDisabled();
    await waitFor(() => expect(screen.getByLabelText("Resuelta el")).toHaveValue("2026-06-15"));
    expect(screen.getByRole("button", { name: "Confirmar cierre" })).toBeEnabled();
  });

  it("si no se puede leer, deja cerrar con la fecha a mano", async () => {
    abrir(() => Promise.reject(new Error("sin red")));
    await waitFor(() => expect(screen.getByRole("button", { name: "Confirmar cierre" })).toBeEnabled());
  });
});
