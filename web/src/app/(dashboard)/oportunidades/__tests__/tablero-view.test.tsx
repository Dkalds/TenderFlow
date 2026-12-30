/**
 * CU-28 — el tablero filtra en servidor y dice de qué universo habla.
 *
 * La API va doblada en `fetch` y los hooks son los de verdad: lo que se fija es
 * qué parámetros salen hacia `GET /pursuits` y qué dice la pantalla con lo que
 * vuelve.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { callMethod, callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";
import type { Pursuit } from "@/hooks/use-pursuits";
import { conProveedores } from "@/test/proveedores";
import { DialogoCierreTablero } from "../_components/dialogo-cierre";
import TableroView from "../_components/tablero-view";
import { FILTROS_VACIOS, SIN_RESPONSABLE, TOPE_TABLERO, type FiltrosTablero } from "../_lib/filtros-tablero";
import { oportunidad } from "./oportunidad";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() } }));
vi.mock("@/hooks/use-organization", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-organization")>()),
  useActiveOrganizationId: () => 7,
}));

/** Una fila del listado, con plazo y responsable y sin órgano publicado. */
const fila = (id: number, tender_title: string, cambios: Partial<Pursuit> = {}) =>
  oportunidad({
    id,
    licitacion_id: `EXP-${id}`,
    tender_title,
    tender_organo: null,
    tender_deadline: "2026-10-15T10:00:00Z",
    responsible_user_id: 5,
    responsible_name: "Ana Ruiz",
    ...cambios,
  });

function servir(items: Pursuit[], total = items.length) {
  const fetchMock = vi.fn(async (...call: unknown[]) => {
    const url = callUrl(call);
    if (url.startsWith("/api/v1/pursuits/metrics")) {
      return jsonResponse({
        organization_id: 7,
        pipeline_value_eur: 0,
        pipeline_sin_importe: 0,
        prevision_trimestral: {},
        pursuits_won: 0,
        awarded_amount_eur: 0,
        oportunidades_por_estado: [{ estado: "identified", n: 9, importe_eur: 4_000_000, sin_importe: 0 }],
      });
    }
    if (url.startsWith("/api/v1/pursuits"))
      return jsonResponse({ organization_id: 7, limit: 200, offset: 0, items, total });
    return jsonResponse(url.startsWith("/api/v1/etiquetas/por-objeto") ? { por_objeto: {} } : []);
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

/** Los parámetros de la última petición del listado, cuando haya salido. */
async function peticionDelListado(fetchMock: ReturnType<typeof servir>): Promise<URLSearchParams> {
  const listados = () =>
    fetchMock.mock.calls.filter(
      (call) => callMethod(call) === "GET" && /^\/api\/v1\/pursuits(\?|$)/.test(callUrl(call)),
    );
  await waitFor(() => expect(listados().length).toBeGreaterThan(0));
  return new URL(callUrl(listados().at(-1)!), "http://x").searchParams;
}

function montar(filtros: Partial<FiltrosTablero> = {}) {
  const espias = { onCambiar: vi.fn(), onLimpiar: vi.fn() };
  const vista = (cambios: Partial<FiltrosTablero>) => (
    <TableroView filtros={{ ...FILTROS_VACIOS, ...cambios }} {...espias} />
  );
  const { rerender } = render(vista(filtros), { wrapper: conProveedores() });
  return { ...espias, filtrar: (cambios: Partial<FiltrosTablero>) => rerender(vista(cambios)) };
}

afterEach(() => vi.unstubAllGlobals());

describe("TableroView", () => {
  it("pide los filtros al servidor en vez de filtrar la página en el navegador", async () => {
    const fetchMock = servir([fila(1, "Soporte SAP de nóminas")]);
    montar({ q: "nóminas", etiqueta: "4", responsable: "5", plazo: "7d", accion: "vencida" });

    expect(Object.fromEntries(await peticionDelListado(fetchMock))).toMatchObject({
      q: "nóminas",
      etiqueta: "4",
      responsible_user_id: "5",
      plazo: "7d",
      accion: "vencida",
      limit: String(TOPE_TABLERO),
      organization_id: "7",
    });
  });

  it("«sin responsable» se pide como tal, no como un usuario", async () => {
    const fetchMock = servir([fila(1, "Soporte SAP")]);
    montar({ responsable: SIN_RESPONSABLE });

    const params = await peticionDelListado(fetchMock);
    expect(params.get("sin_responsable")).toBe("true");
    expect(params.has("responsible_user_id")).toBe(false);
  });

  it("con filtros dice cuántas casan, que la tira es de toda la organización y qué cuenta el plazo", async () => {
    servir([fila(1, "Soporte SAP de nóminas")]);
    montar({ plazo: "vencido" });

    expect(
      await screen.findByText(
        "1 oportunidad casa con los filtros; la tira de arriba es de toda la organización. El plazo solo cuenta las abiertas sin presentar.",
      ),
    ).toBeInTheDocument();
  });

  it("el importe de la fase es el de toda la organización: con filtros no se pinta", async () => {
    servir([fila(1, "Soporte SAP")]);
    montar();
    expect((await screen.findByText(/en licitación/)).parentElement).toHaveTextContent(/^4.*en licitación$/);
    cleanup();

    montar({ q: "SAP" });
    await screen.findByText(/casa con los filtros/);
    expect(screen.queryByText(/en licitación/)).not.toBeInTheDocument();
  });

  it("si el conjunto no cabe, lo dice en vez de presentar las que caben como todas", async () => {
    servir([fila(1, "Uno"), fila(2, "Dos")], 340);
    montar();

    expect(await screen.findByText(/Hay 340 oportunidades\./)).toBeInTheDocument();
    expect(screen.getByText(/Se ven las 2 con actividad más reciente/)).toBeInTheDocument();
  });

  it("sin filtros ni recorte no añade ningún aviso", async () => {
    servir([fila(1, "Uno")]);
    montar();

    await screen.findAllByText("Uno");
    expect(screen.queryByText(/casan? con los filtros|Hay \d+ oportunidades/)).not.toBeInTheDocument();
  });

  it("un filtro sin resultados ofrece quitarlo; sin filtros, el vacío de siempre", async () => {
    servir([]);
    const { onLimpiar } = montar({ q: "zzz" });

    fireEvent.click(await screen.findByRole("button", { name: "Quitar filtros" }));
    expect(onLimpiar).toHaveBeenCalledTimes(1);
    expect(screen.queryByText("Todavía no hay oportunidades")).not.toBeInTheDocument();
  });

  it("cada fase va por plazo, lo que no tiene fecha al final, y no por el orden en que llega", async () => {
    servir([
      fila(1, "Sin fecha A", { tender_deadline: null }),
      fila(2, "Vence tarde", { tender_deadline: "2026-12-01T10:00:00Z" }),
      fila(3, "Sin fecha B", { tender_deadline: null }),
      fila(4, "Vence antes"),
    ]);
    montar();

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
    servir([fila(1, "Abierta"), fila(2, "Terminada", { status: "won", outcome: "won" })]);
    montar();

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
    servir([fila(1, "Abierta")]);
    montar();

    const tarjeta = (await screen.findByText("Abierta")).closest("article")!;
    const dataTransfer = { setData: vi.fn(), effectAllowed: "" };
    fireEvent.dragStart(tarjeta, { dataTransfer });
    const carril = screen.getByRole("button", { name: "Cerradas, 0" });
    fireEvent.dragOver(carril, { dataTransfer });
    fireEvent.drop(carril, { dataTransfer });

    expect(await screen.findByRole("dialog")).toBeInTheDocument();
  });

  it("en móvil se ve una fase cada vez, y arranca en la primera que tiene algo", async () => {
    servir([fila(1, "En marcha", { status: "preparing" })]);
    montar();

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
    servir([fila(1, "Uno")]);
    const { onCambiar } = montar();

    const boton = await screen.findByRole("button", { name: "Filtros" });
    expect(screen.queryByRole("textbox", { name: "Buscar oportunidad" })).not.toBeInTheDocument();
    fireEvent.click(boton);
    expect(boton).toHaveAttribute("aria-expanded", "true");
    fireEvent.change(screen.getByRole("textbox", { name: "Buscar oportunidad" }), { target: { value: "SAP" } });
    expect(onCambiar).toHaveBeenCalledWith({ q: "SAP" });
  });

  it("borrar una búsqueda sin resultados no cierra los filtros ni anuncia un tablero vacío", async () => {
    servir([]);
    const { filtrar } = montar({ q: "zzz" });
    await screen.findByText("Ninguna oportunidad con estos filtros");
    fireEvent.click(screen.getByRole("button", { name: "Filtros activos" }));
    const buscador = screen.getByRole("textbox", { name: "Buscar oportunidad" });

    filtrar({ q: "" });
    expect(buscador).toBeInTheDocument();
    expect(screen.queryByText("Todavía no hay oportunidades")).not.toBeInTheDocument();
  });

  it("si el listado falla, en móvil los filtros siguen a mano", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("sin red")));
    montar({ plazo: "7d" });

    await screen.findByText("No se pudieron cargar las oportunidades");
    expect(screen.getByRole("button", { name: "Filtros activos" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Identificada 0" })).not.toBeInTheDocument();
  });

  it("si lo único que hay está cerrado, «Cerradas» se abre sola", async () => {
    servir([fila(1, "Perdida hace tiempo", { status: "lost", outcome: "lost" })]);
    montar({ q: "tiempo" });

    await screen.findByText("Perdida hace tiempo");
    expect(screen.getByRole("region", { name: "Cerradas" })).not.toHaveClass("md:hidden");
  });
});

describe("DialogoCierreTablero", () => {
  const presentada = fila(9, "Gestión documental", { status: "submitted", submitted_at: "2026-05-04T10:00:00Z" });

  function abrir(detalle: () => Promise<Response>) {
    vi.stubGlobal("fetch", vi.fn(detalle));
    render(<DialogoCierreTablero pursuit={presentada} onCancelar={vi.fn()} onConfirmar={vi.fn()} />, {
      wrapper: conProveedores(),
    });
    fireEvent.click(screen.getByRole("button", { name: "Ganada" }));
    fireEvent.change(screen.getByLabelText("Importe adjudicado (€)"), { target: { value: "1000" } });
  }
  const confirmar = () => screen.getByRole("button", { name: "Confirmar cierre" });

  it("la fila del listado no trae la adjudicación: la busca y propone su fecha", async () => {
    abrir(async () => jsonResponse({ ...presentada, adjudicacion: { fecha_adjudicacion: "2026-06-15" } }));
    // Hasta saberlo no se confirma con la fecha de hoy.
    expect(confirmar()).toBeDisabled();
    await waitFor(() => expect(screen.getByLabelText("Resuelta el")).toHaveValue("2026-06-15"));
    expect(confirmar()).toBeEnabled();
  });

  it("si no se puede leer, deja cerrar con la fecha a mano", async () => {
    abrir(() => Promise.reject(new Error("sin red")));
    await waitFor(() => expect(confirmar()).toBeEnabled());
  });
});
